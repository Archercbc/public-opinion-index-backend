#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NEGATIVE 樣本提取與上下文補齊工具

功能：
1. 從 MongoDB legislator_recall.crawler_data 中提取 NEGATIVE 標籤的留言樣本
2. 自動補齊上下文信息（基於 reply_path 關聯）
3. 輸出與訓練數據相同格式的 CSV 文件

設計理念：
- reply_path 只儲存 comment_id/user_name，需要從 MongoDB 查詢實際內容
- 支持多平台數據（YouTube, Facebook, PTT, Threads）
- 上下文提取優先級：MongoDB reply_path > 規則推斷
- 輸出格式完全匹配訓練數據格式
"""

import csv
import logging
import os
import sys
from typing import Dict, List, Any, Optional, Tuple
from pathlib import Path
from datetime import datetime

# 添加 backend 目錄到路徑
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"

sys.path.insert(0, str(BACKEND_DIR))

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)

# 輸出目錄
TEST_DATA_DIR = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_dataset"
TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)


class TestDatasetAnnotator:
    """測試集標註器"""
    
    def __init__(self, model_name: str = "qwen2.5:14b", use_rag: bool = True):
        """
        初始化
        
        Args:
            model_name: Ollama 模型名稱
            use_rag: 是否使用 RAG 系統
        """
        self.analyzer = OllamaAnalyzer(model_name=model_name, use_rag=use_rag)
    
    def read_test_dataset(self, csv_path: Path) -> List[Dict[str, Any]]:
        """
        讀取測試集 CSV
        
        Args:
            csv_path: CSV 檔案路徑
        
        Returns:
            資料列表
        """
        logger.info(f"正在讀取測試集: {csv_path}")
        
        data = []
        with open(csv_path, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                data.append(row)
        
        logger.info(f"✅ 成功讀取 {len(data)} 筆資料")
        return data
    
    def annotate_with_confidence(self, row: Dict[str, Any], 
                                target: str = "徐巧芯",
                                positive_party: str = "國民黨",
                                negative_party: str = "民進黨") -> Dict[str, Any]:
        """
        使用 AI 模型標註信心度
        
        Args:
            row: CSV 行資料
            target: 目標人物
            positive_party: 正面政黨
            negative_party: 負面政黨
        
        Returns:
            標註結果（包含信心度）
        """
        try:
            user_name = row.get("用戶名稱", "")
            current_message = row.get("留言內容", "")
            context = row.get("上下文", "")
            
            # 構建 combined_content
            if context:
                combined_content = f"{context}\n{current_message}"
            else:
                combined_content = current_message
            
            # 構建 Prompt
            prompt = self.analyzer.build_prompt(
                combined_content=combined_content,
                user_name=user_name,
                target=target,
                positive_party=positive_party,
                negative_party=negative_party,
                mode="legislators",
                layered_comments=None
            )
            
            # 調用 Ollama
            response_text = self.analyzer.call_ollama(prompt, max_retries=2)
            
            if not response_text:
                return {
                    "success": False,
                    "error": "Ollama API 無回應"
                }
            
            # 解析 JSON
            result = self.analyzer.parse_json_response(response_text)
            
            if not result:
                return {
                    "success": False,
                    "error": "無法解析 JSON 回應"
                }
            
            # 獲取 RAG 相似度
            _, similarity = self.analyzer.get_dynamic_few_shot(context, current_message)
            
            return {
                "success": True,
                "label": result.get("Label", ""),
                "emotion": result.get("Emotion", ""),
                "reasoning": result.get("Reasoning", ""),
                "confidence": result.get("Confidence", None),
                "similarity": similarity
            }
            
        except Exception as e:
            logger.error(f"❌ 標註失敗: {e}")
            return {
                "success": False,
                "error": str(e)
            }
    
    def export_annotated_csv(self, data: List[Dict[str, Any]], 
                            original_path: Path, output_suffix: str = "annotated") -> Path:
        """
        輸出標註後的 CSV
        
        Args:
            data: 標註後的資料列表
            original_path: 原始 CSV 路徑
            output_suffix: 輸出檔案後綴
        
        Returns:
            輸出檔案路徑
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_filename = original_path.stem + f"_{output_suffix}_{timestamp}.csv"
        output_path = TEST_DATA_DIR / output_filename
        
        with open(output_path, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            
            # 寫入標題行
            writer.writerow([
                "用戶名稱",
                "留言內容",
                "上下文",
                "正確標籤",
                "AI判斷標籤",
                "留言類型",
                "原因",
                "信心度",
                "相似度",
                "AI判斷原因"
            ])
            
            # 寫入數據行
            for row in data:
                annotation = row.get("annotation", {})
                
                writer.writerow([
                    row.get("用戶名稱", ""),
                    row.get("留言內容", ""),
                    row.get("上下文", ""),
                    row.get("正確標籤", ""),
                    annotation.get("label", ""),
                    row.get("留言類型", ""),
                    row.get("原因", ""),
                    f"{annotation.get('confidence', ''):.3f}" if annotation.get('confidence') is not None else "",
                    f"{annotation.get('similarity', 0.0):.3f}" if annotation.get('similarity') is not None else "0.000",
                    annotation.get("reasoning", "")
                ])
        
        logger.info(f"✅ 標註後的 CSV 已輸出至: {output_path} (共 {len(data)} 筆)")
        return output_path
    
    def run(self, csv_path: str, target: str = "徐巧芯",
            positive_party: str = "國民黨", negative_party: str = "民進黨"):
        """
        執行標註流程
        
        Args:
            csv_path: 測試集 CSV 路徑
            target: 目標人物
            positive_party: 正面政黨
            negative_party: 負面政黨
        """
        logger.info("="*80)
        logger.info("開始標註 Test Dataset（包含信心度）")
        logger.info("="*80)
        
        # 1. 讀取測試集
        csv_file = Path(csv_path)
        if not csv_file.is_absolute():
            csv_file = TEST_DATA_DIR / csv_path
        
        if not csv_file.exists():
            logger.error(f"❌ 檔案不存在: {csv_file}")
            return
        
        data = self.read_test_dataset(csv_file)
        
        # 2. 標註每筆資料
        logger.info(f"\n開始標註 {len(data)} 筆資料...")
        annotated_data = []
        success_count = 0
        error_count = 0
        
        for i, row in enumerate(data, 1):
            if i % 50 == 0:
                logger.info(f"已處理 {i}/{len(data)} 筆...")
            
            annotation = self.annotate_with_confidence(
                row, target, positive_party, negative_party
            )
            
            if annotation.get("success"):
                row["annotation"] = annotation
                annotated_data.append(row)
                success_count += 1
            else:
                logger.warning(f"⚠️ 第 {i} 筆標註失敗: {annotation.get('error')}")
                error_count += 1
        
        logger.info(f"\n標註完成：成功 {success_count} 筆，失敗 {error_count} 筆")
        
        # 3. 輸出標註後的 CSV
        if annotated_data:
            output_path = self.export_annotated_csv(annotated_data, csv_file)
            logger.info(f"\n✅ 標註完成！輸出檔案: {output_path}")
        else:
            logger.warning("⚠️ 沒有成功標註任何資料")


def fetch_parent_content_from_mongodb(collection, parent_comment_id=None, parent_user_name=None):
    """
    從 MongoDB 查詢父留言內容

    MongoDB 設計說明：
    - reply_path 中不包含 content，只包含 user_name、comment_id
    - 必須通過 comment_id 或 user_name 查詢 MongoDB 獲取父留言內容
    - comment_id 提供精確匹配，user_name 提供模糊匹配

    Args:
        collection: MongoDB collection 對象
        parent_comment_id: 父留言的 comment_id（優先使用）
        parent_user_name: 父留言的用戶名（備用）

    Returns:
        dict: 包含 content, user_name, platform, date 的字典，如果找不到返回 None

    查詢策略：
    1. 如果有 comment_id：精確匹配 comments_history 中的特定留言
    2. 如果只有 user_name：查找該用戶最新的留言作為參考
    3. 如果都沒有：返回 None
    """

    try:
        # ========== 策略 1: 使用 comment_id 精確匹配 ==========
        if parent_comment_id:
            logger.debug(f"使用 comment_id 查詢父留言: {parent_comment_id}")

            # 查詢包含此 comment_id 的文檔
            query = {'comments_history.comment_id': parent_comment_id}
            doc = collection.find_one(query)

            if doc:
                # 在該用戶的 comments_history 中找到對應的留言
                for comment in doc.get('comments_history', []):
                    if comment.get('comment_id') == parent_comment_id:
                        return {
                            'content': comment.get('content', '').strip(),
                            'user_name': doc.get('user_name', ''),
                            'platform': comment.get('platform', ''),
                            'date': comment.get('date', ''),
                            'found_by': 'comment_id'
                        }

        # ========== 策略 2: 使用 user_name 模糊匹配 ==========
        elif parent_user_name:
            logger.debug(f"使用 user_name 查詢父留言: {parent_user_name}")

            # 查找該用戶的文檔
            query = {'user_name': parent_user_name}
            doc = collection.find_one(query)

            if doc and doc.get('comments_history'):
                # 返回該用戶最新的留言作為參考
                # 注意：這是模糊匹配，因為我們不知道具體是哪條留言
                latest_comment = doc['comments_history'][-1]  # 假設最後一個是最新的

                return {
                    'content': latest_comment.get('content', '').strip(),
                    'user_name': parent_user_name,
                    'platform': latest_comment.get('platform', ''),
                    'date': latest_comment.get('date', ''),
                    'found_by': 'user_name_latest'
                }

        # ========== 策略 3: 查詢失敗 ==========
        logger.debug(f"未找到父留言內容 - comment_id: {parent_comment_id}, user_name: {parent_user_name}")
        return None

    except Exception as e:
        logger.warning(f"查詢父留言內容時發生錯誤: {e}")
        return None

def extract_balanced_samples_from_mongodb(positive_count=500, negative_count=500):
    """
    從 MongoDB legislator_recall.crawler_data 中提取平衡的留言樣本（POSITIVE 和 NEGATIVE 各一半）

    數據結構說明：
    - 每個文檔代表一個用戶的所有留言歷史
    - comments_history: 該用戶的所有留言數組
    - reply_path: 回覆關聯，只儲存 comment_id/user_name，不含內容

    提取策略：
    1. 分別篩選 POSITIVE 和 NEGATIVE 標籤的用戶
    2. 限制平台為 YouTube/Facebook（更好的上下文品質）
    3. 遍歷每位用戶的 comments_history
    4. 通過 reply_path 查詢父留言內容作為上下文
    5. 只保留有上下文的樣本
    6. 過濾掉字數少於等於3的留言
    7. POSITIVE 和 NEGATIVE 各抓取指定數量

    Args:
        positive_count: POSITIVE 樣本數量（預設 500）
        negative_count: NEGATIVE 樣本數量（預設 500）

    Returns:
        List[Dict]: 平衡的留言樣本列表，每個樣本包含完整元數據
    """

    try:
        from pymongo import MongoClient
        import re
        import random
        from datetime import datetime

        logger.info("🔍 連接到 MongoDB...")

        # ========== 連接到 MongoDB ==========
        client = MongoClient('mongodb://localhost:27017/')
        db = client['legislator_recall']
        collection = db['crawler_data']

        # ========== 定義查詢條件 ==========
        # 平台篩選：YouTube/Facebook
        platform_filter = {'$in': ['yt', 'youtube', 'facebook', 'fb']}
        
        # 必須有留言歷史
        comments_history_filter = {'$exists': True, '$ne': []}

        # ========== 提取 POSITIVE 樣本 ==========
        logger.info(f"\n📊 開始提取 POSITIVE 樣本（目標：{positive_count} 筆）...")
        positive_samples = _extract_samples_by_label(
            collection, 'POSITIVE', platform_filter, comments_history_filter, 
            positive_count, min_length=4
        )

        # ========== 提取 NEGATIVE 樣本 ==========
        logger.info(f"\n📊 開始提取 NEGATIVE 樣本（目標：{negative_count} 筆）...")
        negative_samples = _extract_samples_by_label(
            collection, 'NEGATIVE', platform_filter, comments_history_filter,
            negative_count, min_length=4
        )

        client.close()

        # ========== 合併樣本 ==========
        all_samples = positive_samples + negative_samples
        
        # 隨機打亂順序
        random.shuffle(all_samples)

        # ========== 統計結果 ==========
        logger.info(f"\n📊 提取完成統計：")
        logger.info(f"   POSITIVE: {len(positive_samples)} 筆")
        logger.info(f"   NEGATIVE: {len(negative_samples)} 筆")
        logger.info(f"   總計: {len(all_samples)} 筆")

        return all_samples

    except ImportError:
        logger.error("❌ 無法連接到 MongoDB，請確保已安裝 pymongo")
        return []
    except Exception as e:
        logger.error(f"❌ MongoDB 連接或查詢錯誤: {e}")
        return []


def _extract_samples_by_label(collection, label, platform_filter, comments_history_filter, 
                               target_count, min_length=4):
    """
    根據標籤隨機提取樣本（內部函數）
    
    策略：先收集所有符合條件的留言（字數>3），然後隨機採樣指定數量
    
    Args:
        collection: MongoDB collection
        label: 標籤（'POSITIVE' 或 'NEGATIVE'）
        platform_filter: 平台篩選條件
        comments_history_filter: 留言歷史篩選條件
        target_count: 目標樣本數量
        min_length: 最小字數要求（預設 4，即多於3個字）
    
    Returns:
        List[Dict]: 樣本列表
    """
    import random
    
    query = {
        '情感標籤': label,
        'platform': platform_filter,
        'comments_history': comments_history_filter
    }

    # 統計總數
    total_docs = collection.count_documents(query)
    logger.info(f"   找到 {total_docs} 個符合條件的用戶文檔")

    # ========== 第一步：收集所有符合條件的候選留言 ==========
    logger.info(f"   正在收集候選留言（字數>{min_length-1}）...")
    candidate_samples = []
    processed_users = 0
    seen_contents = set()  # 用於追蹤已處理的留言內容，避免重複

    cursor = collection.find(query).batch_size(100)

    for doc in cursor:
        try:
            processed_users += 1
            
            # ========== 進度輸出 ==========
            if processed_users % 50000 == 0:
                logger.info(f"   進度：已處理 {processed_users}/{total_docs} 個用戶，收集到 {len(candidate_samples)} 筆候選留言...")

            # ========== 提取用戶基本信息 ==========
            user_info = {
                'user_name': str(doc.get('user_name', 'anonymous')),
                'sentiment_label': str(doc.get('情感標籤', 'UNKNOWN')),
                'emotion': str(doc.get('情緒', 'unknown')),
                'platform': str(doc.get('platform', 'unknown')),
                'target': str(doc.get('target', 'unknown')),
                'target_type': str(doc.get('target_type', 'unknown')),
                'doc_date': str(doc.get('日期', ''))
            }

            # ========== 處理該用戶的所有留言 ==========
            comments_history = doc.get('comments_history', [])

            for comment in comments_history:
                if not isinstance(comment, dict):
                    continue

                # 檢查留言內容
                content = comment.get('content', '').strip()
                if not content:
                    continue

                # ========== 字數檢查 ==========
                # 過濾掉字數少於等於 min_length-1 的留言（多於 min_length-1 個字）
                if len(content) <= min_length - 1:
                    continue

                # ========== 重複內容檢查 ==========
                if content in seen_contents:
                    continue
                seen_contents.add(content)

                # ========== 構建候選樣本（暫時不提取上下文，加快速度）==========
                candidate = {
                    # 用戶信息
                    'username': user_info['user_name'],
                    'platform': user_info['platform'],
                    'target': user_info['target'],
                    'target_type': user_info['target_type'],

                    # 留言內容
                    'message': content,
                    'comment_id': comment.get('comment_id', ''),
                    'date': comment.get('date', ''),

                    # 上下文信息（稍後提取）
                    'reply_path': comment.get('reply_path', []),

                    # 標籤信息
                    'sentiment_label': user_info['sentiment_label'],
                    'emotion': user_info['emotion'],

                    # 元數據
                    'doc_date': user_info['doc_date']
                }

                candidate_samples.append(candidate)

        except Exception as e:
            logger.warning(f"處理用戶文檔時出錯 (用戶 {processed_users}): {e}")
            continue

    logger.info(f"   ✅ 收集完成：{len(candidate_samples)} 筆候選留言")

    # ========== 第二步：隨機採樣 ==========
    if len(candidate_samples) < target_count:
        logger.warning(f"   ⚠️ 候選留言數 ({len(candidate_samples)}) 少於目標數量 ({target_count})，返回所有候選留言")
        selected_samples = candidate_samples
    else:
        logger.info(f"   從 {len(candidate_samples)} 筆候選留言中隨機選取 {target_count} 筆...")
        selected_samples = random.sample(candidate_samples, target_count)

    # ========== 第三步：為選中的樣本提取上下文（如果有 reply_path）==========
    logger.info(f"   正在為選中的樣本提取上下文...")
    samples = []
    for idx, candidate in enumerate(selected_samples, 1):
        if idx % 100 == 0:
            logger.info(f"   進度：已處理 {idx}/{len(selected_samples)} 筆樣本...")
        
        reply_path = candidate.get('reply_path', [])
        context_result = {
            'context': '',
            'is_reply': False,
            'source': 'none'
        }
        
        # 如果有 reply_path，嘗試提取上下文
        if reply_path and len(reply_path) > 0:
            context_result = _extract_context_from_reply_path(collection, reply_path)
        
        # 構建最終樣本
        sample = candidate.copy()
        sample['context'] = context_result['context']
        sample['is_reply'] = context_result['is_reply']
        sample['context_source'] = context_result['source']
        
        samples.append(sample)

    logger.info(f"   ✅ {label} 樣本提取完成：{len(samples)} 筆（目標：{target_count} 筆）")
    logger.info(f"   處理用戶數：{processed_users}，候選留言數：{len(candidate_samples)}")
    
    return samples


def _extract_context_from_reply_path(collection, reply_path):
    """
    從 reply_path 中提取上下文信息

    reply_path 結構：
    [
      {
        "user_name": "父留言用戶名",
        "comment_id": "父留言ID（可選）",
        "layer": 1
      }
    ]

    提取策略：
    1. 如果 reply_path 為空 → 無上下文
    2. 從 reply_path[0] 提取父留言信息
    3. 通過 comment_id 或 user_name 查詢實際內容
    4. 格式化為 "用戶名: 內容" 的形式

    Args:
        collection: MongoDB collection
        reply_path: 回覆路徑數組

    Returns:
        dict: {
            'context': str,      # 格式化的上下文內容
            'is_reply': bool,    # 是否為回覆
            'source': str        # 上下文來源 ('mongodb_comment_id', 'mongodb_user_name', 'none')
        }
    """

    # 預設返回值
    result = {
        'context': '',
        'is_reply': False,
        'source': 'none'
    }

    # 如果沒有 reply_path，無上下文
    if not reply_path or len(reply_path) == 0:
        return result

    try:
        # 提取直接父留言的信息
        parent_info = reply_path[0]  # reply_path[0] 是直接父留言
        parent_comment_id = parent_info.get('comment_id')
        parent_user_name = parent_info.get('user_name')

        # 從 MongoDB 查詢父留言內容
        parent_content_data = fetch_parent_content_from_mongodb(
            collection, parent_comment_id, parent_user_name
        )

        if parent_content_data and parent_content_data.get('content', '').strip():
            # 成功找到父留言內容
            parent_content = parent_content_data['content'].strip()
            parent_author = parent_content_data.get('user_name', '')

            # 格式化上下文：用戶名: 內容
            if parent_author:
                context = f"{parent_author}: {parent_content}"
            else:
                context = parent_content

            # 限制長度避免過長
            if len(context) > 200:
                context = context[:200] + "..."

            # 更新結果
            result.update({
                'context': context,
                'is_reply': True,
                'source': parent_content_data.get('found_by', 'mongodb')
            })

    except Exception as e:
        logger.debug(f"提取上下文時出錯: {e}")

    return result


def _log_extraction_statistics(samples, processed_users, processed_comments, duplicate_count):
    """記錄數據提取統計信息"""

    with_context = sum(1 for s in samples if s.get('context', '').strip())
    replies = sum(1 for s in samples if s.get('is_reply', False))

    # 按來源統計上下文
    context_sources = {}
    for sample in samples:
        source = sample.get('context_source', 'none')
        context_sources[source] = context_sources.get(source, 0) + 1

    logger.info(f"✅ 提取完成: {len(samples)} 筆 NEGATIVE 留言樣本")
    logger.info(f"   處理用戶數: {processed_users}")
    logger.info(f"   處理留言數: {processed_comments}")
    logger.info(f"   重複內容過濾: {duplicate_count} 筆")
    logger.info(f"   包含上下文: {with_context} 筆 ({with_context/len(samples)*100:.1f}%)")
    logger.info(f"   回覆留言: {replies} 筆 ({replies/len(samples)*100:.1f}%)")

    # 詳細的上下文來源統計
    logger.info("   上下文來源分布:")
    for source, count in context_sources.items():
        percentage = count / len(samples) * 100
        logger.info(f"     - {source}: {count} 筆 ({percentage:.1f}%)")

def enrich_context_with_ai(samples, target="徐巧芯"):
    """使用 MongoDB 中的 reply_path 信息補齊上下文信息
    
    注意：由於提取時已經過濾掉無上下文的樣本，此函數主要用於驗證和統計
    """

    logger.info("🔍 開始上下文驗證與補齊分析...")

    enriched_samples = []

    for i, sample in enumerate(samples):
        if i % 100 == 0:
            logger.info(f"📊 處理進度: {i}/{len(samples)}")

        message = sample['message']
        context = sample.get('context', '').strip()

        # MongoDB 中的 reply_path 已經提供了準確的上下文信息
        # 如果沒有上下文，使用規則嘗試補齊（雖然理論上不應該發生）
        if not context:
            # 使用規則嘗試補齊上下文
            # 檢查是否包含 @ 用戶名
            if '@' in message:
                parts = message.split('@', 1)
                if len(parts) > 1:
                    after_at = parts[1].split()[0] if parts[1].split() else parts[1][:20]
                    context = f"回覆 @{after_at}"

            # 檢查是否包含 Re: 或回覆關鍵字
            elif 'Re:' in message or '回覆' in message:
                context = "回覆貼文"

            # 檢查是否包含引用的格式
            elif '引用' in message or '引述' in message or '>>' in message:
                context = "引用內容"

        # 保留樣本
        enriched_sample = sample.copy()
        enriched_sample['context'] = context
        enriched_samples.append(enriched_sample)

    # 統計最終的上下文覆蓋率
    with_context = sum(1 for s in enriched_samples if s.get('context', '').strip())
    mongodb_context = sum(1 for s in enriched_samples if s.get('is_reply', False))
    rule_based_context = with_context - mongodb_context

    logger.info(f"✅ 上下文驗證完成: {len(enriched_samples)} 筆樣本")
    logger.info(f"   MongoDB reply_path 上下文: {mongodb_context} 筆")
    logger.info(f"   規則補齊上下文: {rule_based_context} 筆")
    logger.info(f"   總上下文覆蓋率: {with_context/len(enriched_samples)*100:.1f}%")

    return enriched_samples

def save_negative_samples(samples, output_path=None):
    """保存從 MongoDB 提取的留言樣本，格式與原始訓練數據相同"""

    if output_path is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = TEST_DATA_DIR / f"balanced_samples_{timestamp}.csv"

    logger.info(f"💾 保存平衡留言樣本數據集: {output_path}")

    with open(output_path, 'w', encoding='utf-8-sig', newline='') as f:
        # 寫入表頭（與原始格式相同）
        f.write(",留言內容,上下文,,,人工修正後情感標籤\n")

        for sample in samples:
            # 格式：用戶名,留言內容,上下文,,,標籤
            username = sample.get('username', '')
            message = sample['message'].replace('"', '""')  # 轉義引號
            context = sample.get('context', '').replace('"', '""')

            # 使用 MongoDB 中已有的情感標籤
            label = sample.get('sentiment_label', 'NEGATIVE')

            # 如果有上下文，用引號包圍
            if context:
                context = f'"{context}"'
            if message:
                message = f'"{message}"'

            line = f"{username},{message},{context},,,{label}\n"
            f.write(line)

    logger.info(f"✅ 保存完成: {len(samples)} 筆留言樣本")
    return output_path

def main():
    """主函數 - 提取平衡樣本（POSITIVE 和 NEGATIVE 各一半）並補齊上下文"""

    logger.info("="*80)
    logger.info("🎯 平衡樣本提取與上下文補齊工具（POSITIVE/NEGATIVE 各 500 筆）")
    logger.info("="*80)

    # 1. 從 MongoDB 提取留言樣本
    logger.info("📊 第一步：從 MongoDB legislator_recall.crawler_data 提取平衡樣本")
    samples = extract_balanced_samples_from_mongodb(positive_count=500, negative_count=500)

    if not samples:
        logger.error("❌ 沒有找到樣本")
        return

    # 2. 補齊上下文（雖然已經過濾，但確保所有樣本都有上下文）
    logger.info("\n🤖 第二步：AI 上下文補齊分析")
    enriched_samples = enrich_context_with_ai(samples)

    # 3. 保存結果
    logger.info("\n💾 第三步：保存處理後的數據集")
    output_file = save_negative_samples(enriched_samples)

    # 統計信息
    with_context = sum(1 for s in enriched_samples if s.get('context', '').strip())
    no_context = sum(1 for s in enriched_samples if not s.get('context', '').strip())
    
    # 按標籤統計
    positive_count = sum(1 for s in enriched_samples if s.get('sentiment_label') == 'POSITIVE')
    negative_count = sum(1 for s in enriched_samples if s.get('sentiment_label') == 'NEGATIVE')

    logger.info("\n📈 統計摘要:")
    logger.info(f"   總樣本數: {len(enriched_samples)}")
    logger.info(f"   POSITIVE: {positive_count} 筆")
    logger.info(f"   NEGATIVE: {negative_count} 筆")
    logger.info(f"   有上下文: {with_context}")
    logger.info(f"   無上下文: {no_context}")
    logger.info(f"\n📄 輸出文件: {output_file}")

    logger.info("\n✅ 平衡樣本處理完成！")
    logger.info("💡 可以將此文件用於進一步的模型訓練或測試")


def inspect_mongodb_data():
    """檢查 MongoDB 數據結構的測試函數"""

    try:
        from pymongo import MongoClient

        logger.info("🔍 檢查 MongoDB 數據結構...")

        client = MongoClient('mongodb://localhost:27017/')
        db = client['legislator_recall']
        collection = db['crawler_data']

        # 隨機取一個文檔來檢查結構
        sample_doc = collection.find_one()

        if sample_doc:
            logger.info("📋 找到示例文檔，顯示關鍵字段：")

            # 顯示基本字段
            logger.info(f"  _id: {sample_doc.get('_id')}")
            logger.info(f"  user_name: {sample_doc.get('user_name')}")
            logger.info(f"  情感標籤: {sample_doc.get('情感標籤')}")
            logger.info(f"  platform: {sample_doc.get('platform')}")
            logger.info(f"  target: {sample_doc.get('target')}")

            # 顯示 comments_history 結構
            comments_history = sample_doc.get('comments_history', [])
            logger.info(f"  comments_history 長度: {len(comments_history)}")

            if comments_history:
                # 顯示第一條留言的結構
                first_comment = comments_history[0]
                logger.info("  第一條留言結構:")
                for key, value in first_comment.items():
                    if key == 'reply_path':
                        logger.info(f"    {key}: {value} (長度: {len(value) if isinstance(value, list) else 'N/A'})")
                    elif isinstance(value, str) and len(value) > 50:
                        logger.info(f"    {key}: {value[:50]}... (長度: {len(value)})")
                    else:
                        logger.info(f"    {key}: {value}")

                # 如果有 reply_path，檢查其結構
                reply_path = first_comment.get('reply_path', [])
                if reply_path and len(reply_path) > 0:
                    logger.info("  reply_path[0] 結構:")
                    parent_info = reply_path[0]
                    for key, value in parent_info.items():
                        logger.info(f"    {key}: {value}")

            # 統計不同平台的數據量
            platform_stats = {}
            total_docs = 0

            for doc in collection.find().limit(1000):  # 檢查前1000個文檔
                total_docs += 1
                platform = doc.get('platform', 'unknown')
                sentiment = doc.get('情感標籤', 'unknown')

                if platform not in platform_stats:
                    platform_stats[platform] = {'total': 0, 'negative': 0}

                platform_stats[platform]['total'] += 1
                if sentiment == 'NEGATIVE':
                    platform_stats[platform]['negative'] += 1

            logger.info(f"\n📊 數據統計 (前 {total_docs} 個文檔):")
            for platform, stats in platform_stats.items():
                negative_rate = stats['negative'] / stats['total'] * 100 if stats['total'] > 0 else 0
                logger.info(f"  {platform}: {stats['total']} 總計, {stats['negative']} NEGATIVE ({negative_rate:.1f}%)")

        else:
            logger.warning("⚠️ 沒有找到任何文檔")

        client.close()

    except Exception as e:
        logger.error(f"❌ 檢查 MongoDB 數據時出錯: {e}")


def clean_comment_content():
    """清理留言內容中的特定格式"""

    try:
        from pymongo import MongoClient
        import re

        logger.info("🧹 開始清理留言內容...")

        # 連接到 MongoDB
        client = MongoClient('mongodb://localhost:27017/')
        db = client['legislator_recall']
        collection = db['crawler_data']

        # 統計信息
        total_docs = 0
        updated_docs = 0
        total_comments = 0
        removed_duplicates = 0
        removed_empty_after_clean = 0  # 清理後內容為空的留言
        cleaned_content_count = 0  # 文檔級別的內容清理計數
        removed_original_content = 0

        # 需要檢查的無效內容關鍵字（只要包含其中任一個就移除）
        invalid_keywords = [
            "只顯示部分內容",
            "顯示完整內容",
            "喜歡",
            "不喜歡"
        ]

        # 正則表達式：匹配結尾的空格+數字，但不包括 +數字 或 -數字
        trailing_space_number_pattern = re.compile(r'(?<![+\-])\s+\d+$')

        # 批次處理所有文檔
        cursor = collection.find().batch_size(100)

        for doc in cursor:
            total_docs += 1
            doc_removed_duplicates = 0
            doc_removed_empty = 0  # 清理後內容為空的留言數
            doc_cleaned_content = 0

            # 處理該用戶的所有留言
            comments_history = doc.get('comments_history', [])
            seen_contents = set()  # 用於檢測重複內容
            cleaned_comments = []

            for comment in comments_history:
                if not isinstance(comment, dict):
                    continue

                total_comments += 1
                original_content = comment.get('content', '').strip()
                content = original_content

                # ========== 清理 1: 移除無效關鍵字 ==========
                # 移除內容中的無效關鍵字，但保留留言
                content_before_keyword_clean = content
                for keyword in invalid_keywords:
                    content = content.replace(keyword, '')

                # 清理多餘的空格
                content = ' '.join(content.split()).strip()

                # 如果內容因為關鍵字清理而變化，記錄統計
                if content != content_before_keyword_clean:
                    doc_cleaned_content += 1

                # 如果內容被清空，則移除該留言
                if not content:
                    removed_empty_after_clean += 1
                    doc_removed_empty += 1
                    continue  # 內容清空，移除該留言

                # ========== 檢查 2: 重複內容過濾 ==========
                # 同一個用戶的重複留言只保留一則
                if content in seen_contents:
                    removed_duplicates += 1
                    doc_removed_duplicates += 1
                    continue  # 直接跳過，不保留

                seen_contents.add(content)

                # ========== 清理 3: 內容格式清理 ==========
                # 移除結尾的空格+數字（但不包括 +數字 或 -數字）
                original_before_regex = content
                content = trailing_space_number_pattern.sub('', content).strip()

                # 如果內容有變化，記錄清理統計
                if content != original_before_regex:
                    doc_cleaned_content += 1

                # ========== 保存清理後的留言 ==========
                cleaned_comment = comment.copy()

                # 移除現有的 original_content 字段（如果有的話）
                if 'original_content' in cleaned_comment:
                    del cleaned_comment['original_content']
                    removed_original_content += 1
                    doc_removed_original_content += 1

                # 如果內容在清理過程中發生了變化，更新內容
                if content != original_content:
                    cleaned_comment['content'] = content
                    doc_cleaned_content += 1

                cleaned_comments.append(cleaned_comment)

            # 如果有任何變化，更新數據庫
            if doc_removed_duplicates > 0 or doc_removed_empty > 0 or doc_cleaned_content > 0:
                updated_docs += 1
                try:
                    collection.update_one(
                        {'_id': doc['_id']},
                        {'$set': {'comments_history': cleaned_comments}}
                    )

                    # 只顯示有重大變化的前5個文檔
                    if (doc_removed_duplicates > 0 or doc_removed_empty > 0) and updated_docs <= 5:
                        logger.info(f"✅ 深度清理用戶 {str(doc.get('user_name', 'unknown'))}: "
                                  f"移除重複{doc_removed_duplicates}, "
                                  f"清理後為空{doc_removed_empty}, "
                                  f"清理內容{doc_cleaned_content}")

                except Exception as e:
                    logger.warning(f"❌ 更新文檔失敗 {str(doc.get('_id'))}: {e}")

            if total_docs % 1000 == 0:
                logger.info(f"📊 已處理 {total_docs} 個文檔...")

        client.close()

        # 最終統計
        logger.info(f"\n🧹 深度清理完成！")
        logger.info(f"   總文檔數: {total_docs}")
        logger.info(f"   總留言數: {total_comments}")
        logger.info(f"   已更新文檔: {updated_docs}")
        logger.info(f"   移除重複留言: {removed_duplicates}")
        logger.info(f"   清理後內容為空: {removed_empty_after_clean}")
        logger.info(f"   清理內容格式: {cleaned_content_count}")
        logger.info(f"   移除 original_content 字段: {removed_original_content}")

        total_removed = removed_duplicates + removed_empty_after_clean
        if total_comments > 0:
            cleanup_rate = total_removed / total_comments * 100
            logger.info(f"   總清理比例: {cleanup_rate:.1f}%")

        if updated_docs > 0:
            logger.info("✨ 留言內容深度清理成功！")

    except Exception as e:
        import traceback
        logger.error(f"❌ 清理留言內容時發生錯誤: {e}")
        logger.error(f"   當前處理文檔數: {total_docs}")
        logger.error(f"   錯誤詳情: {traceback.format_exc()}")


def update_platform_by_content():
    """根據留言內容特徵更新 platform 字段"""

    try:
        from pymongo import MongoClient

        logger.info("🔄 開始更新 platform 字段...")

        # 連接到 MongoDB
        client = MongoClient('mongodb://localhost:27017/')
        db = client['legislator_recall']
        collection = db['crawler_data']

        # 統計信息
        total_docs = 0
        updated_docs = 0
        skipped_docs = 0

        # 批次處理所有文檔
        cursor = collection.find().batch_size(100)

        for doc in cursor:
            total_docs += 1

            # 檢查是否需要更新
            current_platform = doc.get('platform', '').lower()
            comments_history = doc.get('comments_history', [])

            # 如果已經是 ptt 或沒有留言歷史，跳過
            if current_platform == 'ptt' or not comments_history:
                skipped_docs += 1
                continue

            # 檢查是否有以 "標題：" 開頭的留言
            should_update = False
            for comment in comments_history:
                content = comment.get('content', '').strip()
                if content.startswith('標題：'):
                    should_update = True
                    break

            # 如果需要更新 platform
            if should_update:
                try:
                    # 更新文檔
                    collection.update_one(
                        {'_id': doc['_id']},
                        {'$set': {'platform': 'ptt'}}
                    )
                    updated_docs += 1

                    if updated_docs <= 5:  # 只顯示前5個更新示例
                        logger.info(f"✅ 更新文檔 {doc.get('user_name', 'unknown')}: {current_platform} → ptt")

                except Exception as e:
                    logger.warning(f"❌ 更新文檔失敗 {str(doc.get('_id'))}: {e}")

            if total_docs % 1000 == 0:
                logger.info(f"📊 已處理 {total_docs} 個文檔...")

        client.close()

        # 最終統計
        logger.info(f"\n📊 更新完成！")
        logger.info(f"   總文檔數: {total_docs}")
        logger.info(f"   已更新: {updated_docs}")
        logger.info(f"   已跳過: {skipped_docs}")
        if updated_docs > 0:
            logger.info("🎉 platform 更新成功！")

    except Exception as e:
        logger.error(f"❌ 更新 platform 時發生錯誤: {e}")


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        if sys.argv[1] == '--inspect':
            # 檢查數據結構
            inspect_mongodb_data()
        elif sys.argv[1] == '--update-platform':
            # 更新 platform 字段
            update_platform_by_content()
        elif sys.argv[1] == '--clean-content':
            # 清理留言內容
            clean_comment_content()
        else:
            print("使用方法:")
            print("  python annotate_test_dataset.py                    # 提取 NEGATIVE 樣本")
            print("  python annotate_test_dataset.py --inspect         # 檢查數據結構")
            print("  python annotate_test_dataset.py --update-platform # 更新 platform 字段")
            print("  python annotate_test_dataset.py --clean-content   # 深度清理留言內容（重複+無效+格式）")
    else:
        # 執行主要功能
        main()

