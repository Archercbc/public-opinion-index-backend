#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
將 MongoDB 中的舊格式資料遷移到新格式（comments_history）

功能：
1. 將留言內容轉換成新格式（有 comment_history 的版本）
2. 清理留言內容（移除 UI 文字、移除結尾空格+數字、過濾空內容和重複內容）
3. 平台標準化（ptt、youtube、threads、facebook）
4. YouTube 平台特殊清理
"""

import os
import sys
import re
import uuid
import logging
from datetime import datetime
from typing import Dict, List, Any, Optional
from collections import defaultdict
from pymongo import MongoClient, UpdateOne
from pymongo.errors import BulkWriteError

# 設定日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('migrate_old_data_to_comments_history.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# MongoDB 配置
MONGO_URI = os.getenv('MONGO_URI', 'mongodb://localhost:27017/')
DB_NAME = os.getenv('DB_NAME', 'legislator_recall')
COLLECTION_NAME = 'crawler_data'

# 平台標準化映射
PLATFORM_MAP = {
    "yt": "youtube",
    "youtube": "youtube",
    "fb": "facebook",
    "facebook": "facebook",
    "ptt": "ptt",
    "threads": "threads",
    "ig": "facebook"
}


class OldDataMigrator:
    """舊資料遷移器"""
    
    def __init__(self, mongo_uri: str = MONGO_URI, db_name: str = DB_NAME):
        """初始化遷移器"""
        self.client = MongoClient(mongo_uri)
        self.db = self.client[db_name]
        self.collection = self.db[COLLECTION_NAME]
        logger.info(f"✅ 連接 MongoDB: {db_name}")
    
    def normalize_platform(self, platform_str: Optional[str]) -> str:
        """
        平台名稱標準化
        
        Args:
            platform_str: 原始平台名稱
            
        Returns:
            str: 標準化後的平台名稱（ptt、youtube、threads、facebook）
        """
        if not platform_str:
            return "ptt"
        
        platform_lower = platform_str.lower().strip()
        return PLATFORM_MAP.get(platform_lower, "ptt")
    
    def clean_content(self, content: str, platform: str = None) -> str:
        """
        清理留言內容
        
        Args:
            content: 原始留言內容
            platform: 平台名稱（如果是 youtube 會進行特殊清理）
            
        Returns:
            str: 清理後的留言內容
        """
        if not content or not isinstance(content, str):
            return ""
        
        # 檢查是否為純 "+1" 或 "-1" 內容（需要特別保護）
        is_only_plus_minus_one = content.strip() in ['+1', '-1']
        
        # 1. 移除 UI 文字（但不要移除 "+1" 或 "-1" 中的文字）
        if not is_only_plus_minus_one:
            invalid_keywords = ["只顯示部分內容", "顯示完整內容", "喜歡", "不喜歡"]
            for keyword in invalid_keywords:
                content = content.replace(keyword, '')
        
        # 2. YouTube 平台特殊清理（但不要清理 "+1" 或 "-1"）
        if platform == "youtube" and not is_only_plus_minus_one:
            # 移除 YouTube 影片標題前綴
            video_title_patterns = [
                r'^來源[：:]\s*\[[^\]]+\]\s*[^：:]+[：:]\s*',
                r'^來源[：:]\s*[^：:]+[：:]\s*',
                r'^\[[^\]]+\]\s*[^：:]+[：:]\s*',
                r'^來源[：:]\s*',
            ]
            for pattern in video_title_patterns:
                content = re.sub(pattern, '', content, flags=re.IGNORECASE | re.MULTILINE)
        
        # 3. 移除結尾空格+數字（保留 +1, -1）
        # 如果內容不是純 "+1" 或 "-1"，才執行此清理
        if not is_only_plus_minus_one:
            content = re.sub(r'(?<![+\-])\s+\d+$', '', content).strip()
        
        # 4. 合併多餘空格（但保留 "+1" 和 "-1"）
        if is_only_plus_minus_one:
            # 如果是純 "+1" 或 "-1"，只移除首尾空格
            content = content.strip()
        else:
            # 合併多餘空格
            content = ' '.join(content.split()).strip()
        
        return content
    
    def parse_old_string(self, raw_text: str, platform: str = None) -> List[Dict]:
        """
        解析舊格式字串 -> 新格式 comments_history
        
        簡單邏輯：只提取「留言內容：」後面的內容，直到下一個「留言內容：」或結尾
        
        Args:
            raw_text: 舊格式的留言內容字串
            platform: 平台名稱
            
        Returns:
            List[Dict]: 解析後的留言物件列表
        """
        if not raw_text or not isinstance(raw_text, str):
            return []
        
        parsed_list = []
        
        # 使用 --- 分割區塊，然後在每個區塊中提取留言內容
        blocks = re.split(r'\s*---\s*', raw_text)
        
        for block in blocks:
            block = block.strip()
            if not block:
                continue
            
            # 提取這個區塊中的留言內容
            content_match = re.search(r'留言內容[：:]\s*(.*?)(?=\s*(?:時間|日期|time|date)[：:]|\s*留言內容[：:]|$)', block, re.DOTALL | re.IGNORECASE)
            
            if content_match:
                # 找到「留言內容：」標記，提取標記後的內容
                clean_content = content_match.group(1).strip()
            else:
                # 🔥 如果沒有「留言內容：」標記，將整個區塊視為留言內容
                # 但需要移除可能的「平台：」和「時間：」等標記
                clean_content = block
                # 移除開頭的「平台：xxx」標記
                clean_content = re.sub(r'^平台[：:]\s*[^\n]+\n?', '', clean_content, flags=re.IGNORECASE).strip()
                # 移除結尾的「時間：xxx」或「日期：xxx」標記
                clean_content = re.sub(r'\s*(?:時間|日期|time|date)[：:]\s*\d{4}-\d{2}-\d{2}.*$', '', clean_content, flags=re.IGNORECASE).strip()
            
            # 如果內容為空，跳過
            if not clean_content:
                continue
            
            # 從當前區塊中提取日期和標題信息
            context_block = block
            
            # 🔥 重要：完全使用傳入的 platform 參數（來自文檔的 platform 欄位）
            # 不應該從內容中提取平台，因為一個文檔的所有留言都應該來自同一平台
            if platform:
                # 如果傳入了 platform 參數，必須使用它，完全忽略內容中的平台標記
                normalized_platform = self.normalize_platform(platform)
            else:
                # 只有在 platform 參數為空時，才預設為 ptt
                normalized_platform = "ptt"
            
            # 提取日期信息（從上下文區塊中）
            date_match = re.search(r'(時間|日期|time|date)[：:]\s*(\d{4}-\d{2}-\d{2})', context_block, re.IGNORECASE)
            date_str = date_match.group(2).strip() if date_match else None
            
            # 🔥 提取標題信息（僅在 platform 是 ptt 時才提取）
            # 即使內容中有「標題：」，如果外層 platform 不是 ptt，也不應該提取標題
            title = None
            if normalized_platform == "ptt":
                title_match = re.search(r'標題[：:]\s*(.*?)(?=\s*留言內容[：:]|$)', context_block, re.DOTALL | re.IGNORECASE)
                if title_match:
                    title = title_match.group(1).strip()
                    # 如果內容中包含標題，移除標題部分
                    clean_content = re.sub(r'標題[：:]\s*.*?(?=\s*留言內容[：:]|$)', '', clean_content, flags=re.DOTALL).strip()
                    clean_content = re.sub(r'^留言內容[：:]\s*', '', clean_content, flags=re.IGNORECASE).strip()
            
            # 🔥 過濾：檢查是否只有標題但留言內容為空
            # 如果清理後的內容為空，但區塊中有標題，則跳過
            if not clean_content.strip():
                # 檢查是否有標題
                has_title = bool(re.search(r'標題[：:]\s*', context_block, re.IGNORECASE))
                if has_title:
                    continue  # 只有標題但留言內容為空，跳過
            
            # 🔥 過濾：對於非 PTT 平台，如果內容只包含標題（沒有實際留言內容），應該被過濾
            # 檢查 clean_content 是否只包含標題格式的內容
            if normalized_platform != "ptt":
                # 檢查內容是否只包含「標題：」開頭的內容，且沒有其他實際留言
                title_only_pattern = r'^標題[：:]\s*.*$'
                if re.match(title_only_pattern, clean_content.strip(), re.DOTALL | re.IGNORECASE):
                    # 如果內容只包含標題，跳過
                    continue
            
            # 清理內容（根據平台）
            clean_content = self.clean_content(clean_content, normalized_platform)
            
            # 🔥 過濾：純數字且沒有@的留言
            # 檢查是否為純數字（可能包含空格）
            content_without_spaces = clean_content.replace(' ', '').replace('\n', '').replace('\t', '')
            if content_without_spaces.isdigit():
                # 如果是純數字，檢查是否有@符號（表示有上下文）
                if '@' not in clean_content:
                    continue  # 純數字且沒有@，跳過
            
            # 過濾空內容
            if not clean_content:
                continue
            
            comment_obj = {
                "comment_id": str(uuid.uuid4()),
                "content": clean_content,
                "platform": normalized_platform,
                "date": date_str,
                "reply_path": []
            }
            
            # 如果是 PTT 且有標題，暫存標題（稍後用於合併）
            if normalized_platform == "ptt" and title:
                comment_obj["_temp_title"] = title
            
            parsed_list.append(comment_obj)
        
        return parsed_list
    
    def extract_reply_path(self, content: str, user_name: str, user_map: Dict[str, List[Dict]], 
                          target: str = None, visited_users: set = None) -> List[Dict]:
        """
        從留言內容中提取回覆路徑（支援多層回覆鏈）
        
        參考 ollama_analyzer.py 的邏輯：
        - 遞迴構建完整的回覆鏈（A → B → C）
        - 正確處理 layer 值（遞增）
        - 找到最相關的父留言（匹配 @ 提及的內容）
        
        Args:
            content: 留言內容
            user_name: 當前用戶名稱
            user_map: 用戶映射表（user_name -> [docs]）
            target: 目標名稱（用於查詢，可選）
            visited_users: 已訪問的用戶集合（防止循環引用）
            
        Returns:
            List[Dict]: 回覆路徑列表，從最早的父留言到最近的父留言
        """
        reply_path = []
        
        if visited_users is None:
            visited_users = set()
        
        # 🔥 重要：visited_users 存儲的是「被回復的用戶」，用於防止循環引用
        # 例如：A 回復 B，B 回復 A 的情況
        # 這裡不應該檢查「當前用戶」是否在 visited_users 中，因為：
        # 1. 當前用戶可能回復多個不同的用戶
        # 2. visited_users 只應該包含「被回復的用戶」，而不是「當前用戶」
        # 所以這個檢查應該移除，或者改為檢查「被回復的用戶」是否已經訪問過
        
        # 檢查是否為回覆（以 @ 開頭）
        if not content.strip().startswith('@'):
            return reply_path
        
        # 提取被 @ 的用戶名
        mention_match = re.match(r'@([^\s@：:]+)', content)
        if not mention_match:
            return reply_path
        
        mentioned_name_raw = mention_match.group(1)
        
        # 尋找目標用戶
        parent_docs = None
        real_parent_name = None
        
        # 嘗試直接查找
        if f"@{mentioned_name_raw}" in user_map:
            real_parent_name = f"@{mentioned_name_raw}"
            parent_docs = user_map[real_parent_name]
        else:
            # 模糊查找
            for uname in user_map:
                clean_uname = uname.replace('@', '').strip()
                clean_target = mentioned_name_raw.replace('@', '').strip()
                
                if clean_uname == clean_target:
                    real_parent_name = uname
                    parent_docs = user_map[uname]
                    break
                elif (clean_uname.endswith(clean_target) or 
                      clean_target.endswith(clean_uname) or
                      clean_uname.startswith(clean_target) or
                      clean_target.startswith(clean_uname)):
                    real_parent_name = uname
                    parent_docs = user_map[uname]
                    break
        
        if not parent_docs or not real_parent_name:
            return reply_path
        
        # 防止循環引用：檢查被回復的用戶是否已經訪問過
        # visited_users 存儲的是「被回復的用戶」，不是「當前用戶」
        if real_parent_name in visited_users:
            logger.debug(f"   檢測到循環引用：被回復的用戶 {real_parent_name} 已在 visited_users 中，停止查找")
            return reply_path
        
        # 將被回復的用戶加入 visited_users，防止循環
        visited_users.add(real_parent_name)
        
        # 選擇主文檔（優先選擇有 comments_history 的）
        parent_doc = None
        for doc in parent_docs:
            if doc.get('comments_history'):
                parent_doc = doc
                break
        if not parent_doc:
            parent_doc = parent_docs[0] if parent_docs else None
        
        if not parent_doc:
            visited_users.remove(real_parent_name)
            return reply_path
        
        # 從 pending_history 或 comments_history 中獲取父留言
        parent_history = parent_doc.get('pending_history', [])
        if not parent_history:
            parent_history = parent_doc.get('comments_history', [])
        
        if not parent_history:
            visited_users.remove(real_parent_name)
            return reply_path
        
        # 🔥 改進：找到最相關的父留言（匹配 @ 提及的內容）
        # 優先選擇內容與當前留言相關的父留言
        parent_comment = None
        
        # 方法 1: 嘗試找到內容包含被提及用戶名的留言
        for comment in parent_history:
            if isinstance(comment, dict):
                comment_content = comment.get('content', '').strip()
                if comment_content:
                    # 檢查是否包含被提及的用戶名（去除 @ 符號）
                    clean_mentioned = mentioned_name_raw.lower()
                    clean_content = comment_content.lower()
                    if clean_mentioned in clean_content or clean_content.startswith('@'):
                        parent_comment = comment
                        break
        
        # 方法 2: 如果找不到，選擇最新的留言（最後一條）
        if not parent_comment:
            for comment in reversed(parent_history):
                if isinstance(comment, dict) and comment.get('content', '').strip():
                    parent_comment = comment
                    break
        
        # 方法 3: 如果還是找不到，選擇第一個非空內容的留言
        if not parent_comment:
            for comment in parent_history:
                if isinstance(comment, dict) and comment.get('content', '').strip():
                    parent_comment = comment
                    break
        
        if parent_comment:
            parent_comment_id = parent_comment.get('comment_id')
            parent_content = parent_comment.get('content', '').strip()
            
            # 🔥 遞迴構建完整的回覆鏈
            # 如果父留言也是回覆，繼續向上查找
            parent_reply_path = []
            if parent_content and parent_content.strip().startswith('@'):
                # 遞迴查找父留言的回覆鏈
                # 注意：這裡使用 real_parent_name 作為當前用戶名，因為我們要查找的是 real_parent_name 的回復鏈
                logger.info(f"🔄 遞迴查找回復鏈：用戶 {real_parent_name} 的留言 '{parent_content[:50]}...' 也是回復，繼續向上查找")
                logger.info(f"   當前 visited_users: {visited_users}")
                logger.info(f"   遞迴調用參數: content='{parent_content[:50]}...', user_name='{real_parent_name}'")
                
                # 🔥 關鍵修正：visited_users 存儲的是「被回復的用戶」
                # 在遞迴調用前，visited_users 已經包含了 real_parent_name（第 291 行）
                # 但遞迴調用時，我們要查找的是 real_parent_name 回復的對象
                # 所以應該使用當前的 visited_users（已經包含 real_parent_name）
                # 這樣當遞迴中再次遇到 real_parent_name 時，就會被檢測為循環引用
                
                # 提取被回復的用戶名（從 parent_content 中）
                mention_match = re.match(r'@([^\s@：:]+)', parent_content)
                if mention_match:
                    next_parent_name = f"@{mention_match.group(1)}"
                    # 🔥 關鍵：如果下一個要回復的用戶已經在 visited_users 中，說明形成循環
                    # 此時應該完全停止構建回復鏈，包括不加入直接父留言
                    if next_parent_name in visited_users:
                        logger.info(f"   ⚠️ 檢測到循環引用：下一個要回復的用戶 {next_parent_name} 已在 visited_users 中")
                        logger.info(f"   停止構建回復鏈，返回空列表")
                        # 檢測到循環，清空 reply_path 並返回
                        visited_users.remove(real_parent_name)
                        return []
                    else:
                        # 正常遞迴查找
                        parent_reply_path = self.extract_reply_path(
                            parent_content, 
                            real_parent_name, 
                            user_map, 
                            target=target,
                            visited_users=visited_users.copy()  # 使用副本，但已經包含 real_parent_name
                        )
                        logger.info(f"🔄 遞迴結果：找到 {len(parent_reply_path)} 層回復鏈")
                        if parent_reply_path:
                            logger.info(f"   回復鏈: {[p.get('user_name') for p in parent_reply_path]}")
                else:
                    # 無法提取用戶名，不遞迴
                    logger.debug(f"   無法從留言中提取用戶名，不遞迴查找")
            else:
                logger.debug(f"   父留言 '{parent_content[:50]}...' 不是回復（不以 @ 開頭），不遞迴查找")
            
            # 🔥 構建完整的回覆鏈：先加入父留言的回覆鏈，再加入直接父留言
            # layer 值從 1 開始遞增
            current_layer = len(parent_reply_path) + 1
            
            # 🔥 重要：如果 parent_reply_path 為空，且父留言是回復（以 @ 開頭），
            # 檢查是否因為循環引用而停止（通過檢查下一個要回復的用戶是否在 visited_users 中）
            if not parent_reply_path and parent_content and parent_content.strip().startswith('@'):
                mention_match = re.match(r'@([^\s@：:]+)', parent_content)
                if mention_match:
                    next_parent_name = f"@{mention_match.group(1)}"
                    # 如果下一個要回復的用戶已經在 visited_users 中，說明形成循環
                    # 此時不應該加入直接父留言，應該返回空列表
                    if next_parent_name in visited_users:
                        logger.info(f"   ⚠️ 檢測到循環引用：父留言的下一個回復對象 {next_parent_name} 已在 visited_users 中")
                        logger.info(f"   停止構建回復鏈，不加入直接父留言")
                        visited_users.remove(real_parent_name)
                        return []
            
            # 先加入父留言的回覆鏈（如果有的話）
            reply_path.extend(parent_reply_path)
            
            # 再加入直接父留言
            reply_path.append({
                "user_name": real_parent_name,
                "comment_id": parent_comment_id,
                "layer": current_layer
            })
        
        visited_users.remove(real_parent_name)
        return reply_path
    
    def migrate_remaining_docs(self, dry_run: bool = False) -> Dict[str, Any]:
        """
        遷移所有仍有「留言內容」欄位的文檔（不限 target）
        
        Args:
            dry_run: 是否為試運行
            
        Returns:
            Dict[str, Any]: 遷移結果統計
        """
        logger.info("🔄 開始掃描並遷移所有仍有「留言內容」欄位的文檔...")
        
        # 查詢所有仍有「留言內容」欄位的文檔
        query = {'留言內容': {'$exists': True}}
        all_docs = list(self.collection.find(query))
        logger.info(f"  📊 找到 {len(all_docs)} 個仍有「留言內容」欄位的文檔")
        
        if not all_docs:
            logger.info("  ✅ 沒有需要遷移的文檔")
            return {
                'total': 0,
                'migrated': 0,
                'skipped': 0,
                'errors': 0
            }
        
        # 按 target 和 target_type 分組處理
        docs_by_target = defaultdict(lambda: defaultdict(list))
        for doc in all_docs:
            target = doc.get('target', '')
            target_type = doc.get('target_type', 'legislator')
            if target:
                docs_by_target[target][target_type].append(doc)
        
        logger.info(f"  📊 分組完成: {len(docs_by_target)} 個目標")
        
        # 對每個目標執行遷移
        total_migrated = 0
        total_skipped = 0
        total_errors = 0
        
        for target, types_dict in docs_by_target.items():
            for target_type, docs in types_dict.items():
                logger.info(f"  🔄 處理 {target} ({target_type}): {len(docs)} 個文檔")
                # 使用現有的 migrate_target 邏輯，但直接傳入文檔列表
                result = self._migrate_docs_list(docs, target, target_type, dry_run)
                total_migrated += result['migrated']
                total_skipped += result['skipped']
                total_errors += result['errors']
        
        return {
            'total': len(all_docs),
            'migrated': total_migrated,
            'skipped': total_skipped,
            'errors': total_errors
        }
    
    def _migrate_docs_list(self, all_docs: List[Dict], target: str, target_type: str, dry_run: bool = False) -> Dict[str, Any]:
        """
        遷移指定的文檔列表（內部方法，用於 migrate_remaining_docs）
        """
        # 建立用戶映射表
        user_map = {}
        for doc in all_docs:
            user_name = doc.get('user_name', '')
            if user_name:
                if user_name not in user_map:
                    user_map[user_name] = []
                user_map[user_name].append(doc)
        
        updates = []
        migrated_count = 0
        skipped_count = 0
        error_count = 0
        
        # --- 階段一：生成 UUID 與解析內容 ---
        logger.info("  ⚡ 階段一：解析內容並分配 UUID...")
        for user_name, docs in user_map.items():
            for doc in docs:
                try:
                    existing_history = doc.get('comments_history', [])
                    has_old_field = '留言內容' in doc
                    
                    if existing_history and len(existing_history) > 0 and not has_old_field:
                        first_comment = existing_history[0] if isinstance(existing_history, list) else None
                        if (first_comment and 
                            isinstance(first_comment, dict) and 
                            'comment_id' in first_comment and 
                            'content' in first_comment):
                            doc['pending_history'] = existing_history
                            continue
                    
                    old_content = doc.get('留言內容', '')
                    if not old_content or not isinstance(old_content, str):
                        doc['pending_history'] = []
                        skipped_count += 1
                        continue
                    
                    doc_platform = doc.get('platform', '')
                    if doc_platform:
                        normalized_platform = self.normalize_platform(doc_platform)
                    else:
                        normalized_platform = "ptt"
                    
                    doc['pending_history'] = self.parse_old_string(old_content, normalized_platform)
                    
                    for comment in doc['pending_history']:
                        comment['platform'] = normalized_platform
                    
                    if not doc['pending_history']:
                        skipped_count += 1
                        
                except Exception as e:
                    logger.error(f"  ❌ {user_name}: 階段一解析失敗: {e}")
                    error_count += 1
                    doc['pending_history'] = []
                    continue
        
        # --- 階段二：建立關聯與去重，以及 PTT 標題合併 ---
        logger.info("  🔗 階段二：建立回覆關聯並去重，處理 PTT 標題合併...")
        
        for user_name, docs in user_map.items():
            try:
                all_ptt_docs = []
                non_ptt_docs = []
                
                for d in docs:
                    doc_platform = d.get('platform', '')
                    normalized_platform = self.normalize_platform(doc_platform) if doc_platform else "ptt"
                    
                    if normalized_platform == "ptt":
                        all_ptt_docs.append(d)
                    else:
                        non_ptt_docs.append(d)
                
                # 處理 PTT 文檔（與原邏輯相同）
                ptt_title_groups = {}
                ptt_seen_contents = set()
                
                for doc in all_ptt_docs:
                    history = doc.get('pending_history', [])
                    if not history:
                        continue
                    
                    for comment in history:
                        content = comment.get('content', '').strip()
                        if not content:
                            continue
                        
                        title = comment.get('_temp_title', '')
                        if not title:
                            title_match = re.search(r'標題[：:]\s*(.*?)(?=\s*留言內容[：:]|$)', content, re.DOTALL | re.IGNORECASE)
                            if title_match:
                                title = title_match.group(1).strip()
                                content = re.sub(r'標題[：:]\s*.*?(?=\s*留言內容[：:]|$)', '', content, flags=re.DOTALL).strip()
                                content = re.sub(r'^留言內容[：:]\s*', '', content, flags=re.IGNORECASE).strip()
                        
                        clean_content = self.clean_content(content, "ptt")
                        if clean_content:
                            content_key = f"{title}|||{clean_content}" if title else f"|||{clean_content}"
                            if content_key in ptt_seen_contents:
                                continue
                            ptt_seen_contents.add(content_key)
                            
                            if title:
                                if title not in ptt_title_groups:
                                    ptt_title_groups[title] = []
                                ptt_title_groups[title].append(clean_content)
                            else:
                                if '' not in ptt_title_groups:
                                    ptt_title_groups[''] = []
                                ptt_title_groups[''].append(clean_content)
                
                merged_ptt_history = []
                for title, contents in ptt_title_groups.items():
                    if title:
                        if len(contents) > 1:
                            merged_content = f"標題：{title}\n留言內容：{'|'.join(contents)}"
                        else:
                            merged_content = f"標題：{title}\n留言內容：{contents[0]}"
                    else:
                        merged_content = '|'.join(contents) if len(contents) > 1 else contents[0]
                    
                    reply_path = []
                    if contents:
                        first_content = contents[0]
                        if first_content.strip().startswith('@'):
                            path = self.extract_reply_path(first_content, user_name, user_map, target=target)
                            if path:
                                reply_path = path
                    
                    merged_ptt_history.append({
                        "comment_id": str(uuid.uuid4()),
                        "content": merged_content,
                        "platform": "ptt",
                        "date": None,
                        "reply_path": reply_path
                    })
                
                all_history = []
                for doc in non_ptt_docs:
                    history = doc.get('pending_history', [])
                    if history:
                        all_history.extend(history)
                
                final_history = merged_ptt_history + all_history
                
                if not final_history:
                    continue
                
                main_doc = None
                for doc in docs:
                    if '留言內容' in doc:
                        main_doc = doc
                        break
                if not main_doc:
                    for doc in docs:
                        if doc.get('comments_history'):
                            main_doc = doc
                            break
                if not main_doc:
                    main_doc = max(docs, key=lambda d: d.get('last_updated', datetime.min))
                
                if all_ptt_docs:
                    main_doc_platform = "ptt"
                else:
                    main_doc_platform = self.normalize_platform(main_doc.get('platform', '')) if main_doc.get('platform') else "ptt"
                
                has_changes = False
                seen_contents = set()
                unique_history = []
                
                for comment in final_history:
                    content = comment.get('content', '').strip()
                    if not content:
                        continue
                    
                    comment_platform = comment.get('platform', main_doc_platform)
                    dedup_key = content
                    
                    if comment_platform == "ptt" and "留言內容：" in content:
                        content_parts = re.findall(r'留言內容[：:]\s*([^|]+)', content, re.DOTALL)
                        if content_parts:
                            dedup_key = "|".join(sorted([p.strip() for p in content_parts]))
                    
                    if dedup_key in seen_contents:
                        continue
                    seen_contents.add(dedup_key)
                    
                    if not comment.get('reply_path'):
                        reply_content = content
                        if comment_platform == "ptt" and "留言內容：" in content:
                            content_match = re.search(r'留言內容[：:]\s*(.*?)(?=\||$)', content, re.DOTALL)
                            if content_match:
                                reply_content = content_match.group(1).strip()
                        
                        path = self.extract_reply_path(reply_content, user_name, user_map, target=target)
                        if path:
                            comment['reply_path'] = path
                            has_changes = True
                    
                    unique_history.append(comment)
                
                existing_history = main_doc.get('comments_history', [])
                has_old_field = any('留言內容' in d for d in docs)
                
                needs_update = False
                
                if not existing_history:
                    needs_update = True
                elif len(existing_history) != len(unique_history):
                    needs_update = True
                elif has_changes:
                    needs_update = True
                elif has_old_field:
                    needs_update = True
                else:
                    if unique_history and existing_history:
                        if unique_history[0].get('content') != existing_history[0].get('content'):
                            needs_update = True
                
                if needs_update:
                    if not dry_run:
                        doc_id = main_doc.get("_id")
                        if not doc_id:
                            logger.warning(f"  ⚠️ {user_name}: 主文檔沒有 _id，跳過")
                            error_count += 1
                            continue
                        
                        if all_ptt_docs:
                            normalized_platform = "ptt"
                        else:
                            main_platform = main_doc.get('platform', '')
                            normalized_platform = self.normalize_platform(main_platform) if main_platform else "ptt"
                        
                        updates.append(UpdateOne(
                            {"_id": doc_id},
                            {
                                "$set": {
                                    "comments_history": unique_history,
                                    "platform": normalized_platform,
                                    "last_updated": datetime.utcnow()
                                },
                                "$unset": {
                                    "留言內容": "",
                                    "last_analyzer": ""
                                }
                            }
                        ))
                    
                    migrated_count += 1
                    
            except Exception as e:
                logger.error(f"  ❌ {user_name}: 階段二關聯失敗: {e}")
                import traceback
                logger.error(traceback.format_exc())
                error_count += 1
                continue
        
        # --- 階段三：寫入資料庫 ---
        if updates and not dry_run:
            logger.info(f"  💾 階段三：正在寫入 {len(updates)} 筆資料...")
            try:
                batch_size = 500
                total_modified = 0
                for i in range(0, len(updates), batch_size):
                    batch = updates[i:i + batch_size]
                    result = self.collection.bulk_write(batch, ordered=False)
                    total_modified += result.modified_count
                    logger.info(f"  📊 批次 {i//batch_size + 1}: 已更新 {result.modified_count} 個文檔")
                logger.info(f"  ✅ 總共更新 {total_modified} 個文檔")
            except BulkWriteError as e:
                logger.error(f"  ❌ 寫入失敗: {e}")
                error_count += len(updates)
        
        return {
            'target': target,
            'target_type': target_type,
            'total': len(all_docs),
            'migrated': migrated_count,
            'skipped': skipped_count,
            'errors': error_count
        }
    
    def migrate_target(self, target: str, target_type: str = "legislator", dry_run: bool = False) -> Dict[str, Any]:
        """
        遷移特定目標的所有用戶資料（採用二階段處理）
        
        Args:
            target: 目標名稱
            target_type: 目標類型
            dry_run: 是否為試運行
            
        Returns:
            Dict[str, Any]: 遷移結果統計
        """
        logger.info(f"🔄 開始遷移 {target} ({target_type}) 的留言歷史...")
        
        # 1. 載入資料
        query = {
            'target': target,
            'target_type': target_type
        }
        
        all_docs = list(self.collection.find(query))
        logger.info(f"  📊 找到 {len(all_docs)} 個用戶文檔")
        
        if not all_docs:
            logger.warning(f"  ⚠️ 沒有找到 {target} 的資料")
            return {
                'target': target,
                'total': 0,
                'migrated': 0,
                'skipped': 0,
                'errors': 0
            }
        
        # 建立用戶映射表（一個用戶可能有多個文檔）
        user_map = {}
        for doc in all_docs:
            user_name = doc.get('user_name', '')
            if user_name:
                if user_name not in user_map:
                    user_map[user_name] = []
                user_map[user_name].append(doc)
        
        updates = []
        migrated_count = 0
        skipped_count = 0
        error_count = 0
        
        # --- 階段一：生成 UUID 與解析內容 ---
        logger.info("  ⚡ 階段一：解析內容並分配 UUID...")
        for user_name, docs in user_map.items():
            for doc in docs:
                try:
                    # 檢查是否已有正確格式的 comments_history
                    existing_history = doc.get('comments_history', [])
                    has_old_field = '留言內容' in doc
                    
                    # 🔥 重要：如果文檔有舊的「留言內容」欄位，即使已經有 comments_history，也要重新解析
                    # 因為舊的「留言內容」欄位需要被移除，並且可能需要更新 comments_history
                    if existing_history and len(existing_history) > 0 and not has_old_field:
                        # 只有在沒有舊欄位時，才直接使用現有的 comments_history
                        first_comment = existing_history[0] if isinstance(existing_history, list) else None
                        if (first_comment and 
                            isinstance(first_comment, dict) and 
                            'comment_id' in first_comment and 
                            'content' in first_comment):
                            # 已經是正確格式，且沒有舊欄位，跳過
                            doc['pending_history'] = existing_history
                            continue
                    
                    # 從舊格式解析
                    old_content = doc.get('留言內容', '')
                    if not old_content or not isinstance(old_content, str):
                        doc['pending_history'] = []
                        skipped_count += 1
                        logger.debug(f"  ⏭️ {user_name}: 「留言內容」欄位為空或非字串，跳過")
                        continue
                    
                    # 🔥 正確的平台識別邏輯：
                    # 1. 優先使用文檔的 platform 欄位（如果存在）
                    # 2. 如果 platform 為空，才預設為 ptt
                    # 3. 所有從該文檔解析出的留言都應該使用相同的平台
                    doc_platform = doc.get('platform', '')
                    
                    # 標準化平台名稱（yt=youtube, fb=facebook 等）
                    if doc_platform:
                        normalized_platform = self.normalize_platform(doc_platform)
                    else:
                        # platform 為空，預設為 ptt
                        normalized_platform = "ptt"
                    
                    # 解析並暫存（傳入平台名稱，所有留言都使用相同平台）
                    doc['pending_history'] = self.parse_old_string(old_content, normalized_platform)
                    
                    # 🔥 重要：確保所有解析出的留言都使用文檔的平台名稱
                    # 不應該從內容中提取平台，因為一個文檔的所有留言都應該來自同一平台
                    for comment in doc['pending_history']:
                        comment['platform'] = normalized_platform
                    
                    if not doc['pending_history']:
                        skipped_count += 1
                        logger.debug(f"  ⏭️ {user_name}: 解析後沒有產生任何留言（所有留言都被過濾），跳過")
                        
                except Exception as e:
                    logger.error(f"  ❌ {user_name}: 階段一解析失敗: {e}")
                    error_count += 1
                    doc['pending_history'] = []
                    continue
        
        logger.info(f"  ✅ 階段一完成: {sum(len(docs) for docs in user_map.values())} 個文檔已解析")
        
        # --- 階段二：建立關聯與去重，以及 PTT 標題合併 ---
        logger.info("  🔗 階段二：建立回覆關聯並去重，處理 PTT 標題合併...")
        dry_run_details = []  # 用於 dry-run 模式收集詳細資訊
        
        # 處理每個用戶的所有文檔
        for user_name, docs in user_map.items():
            try:
                # 🔥 改進：智能識別 PTT 文檔
                # 🔥 正確邏輯：只根據文檔的 platform 欄位分類
                # 不應該檢查 pending_history，因為所有留言都應該使用文檔的平台
                all_ptt_docs = []
                non_ptt_docs = []
                
                for d in docs:
                    doc_platform = d.get('platform', '')
                    # 標準化平台名稱（如果為空，預設為 ptt）
                    normalized_platform = self.normalize_platform(doc_platform) if doc_platform else "ptt"
                    
                    # 根據標準化後的平台分類
                    if normalized_platform == "ptt":
                        all_ptt_docs.append(d)
                    else:
                        non_ptt_docs.append(d)
                
                # 處理 PTT 文檔：按標題分組
                # 使用 pending_history 中已經解析好的資料（包含標題信息）
                ptt_title_groups = {}
                ptt_seen_contents = set()  # 🔥 用於去重：追蹤已添加的內容
                
                for doc in all_ptt_docs:
                    history = doc.get('pending_history', [])
                    if not history:
                        continue
                    
                    # 使用已解析的 history，每個 comment 應該已經有正確的標題和內容
                    for comment in history:
                        content = comment.get('content', '').strip()
                        if not content:
                            continue
                        
                        # 從 _temp_title 提取標題（階段一時已提取）
                        title = comment.get('_temp_title', '')
                        
                        # 如果沒有 _temp_title，嘗試從內容中提取標題
                        if not title:
                            # 檢查內容是否包含「標題：」和「留言內容：」
                            title_match = re.search(r'標題[：:]\s*(.*?)(?=\s*留言內容[：:]|$)', content, re.DOTALL | re.IGNORECASE)
                            if title_match:
                                title = title_match.group(1).strip()
                                # 移除標題部分，只保留留言內容
                                content = re.sub(r'標題[：:]\s*.*?(?=\s*留言內容[：:]|$)', '', content, flags=re.DOTALL).strip()
                                content = re.sub(r'^留言內容[：:]\s*', '', content, flags=re.IGNORECASE).strip()
                        
                        # 清理內容
                        clean_content = self.clean_content(content, "ptt")
                        if clean_content:
                            # 🔥 去重：檢查是否已經添加過相同的內容（相同標題下）
                            content_key = f"{title}|||{clean_content}" if title else f"|||{clean_content}"
                            if content_key in ptt_seen_contents:
                                continue  # 跳過重複內容
                            ptt_seen_contents.add(content_key)
                            
                            if title:
                                if title not in ptt_title_groups:
                                    ptt_title_groups[title] = []
                                ptt_title_groups[title].append(clean_content)
                            else:
                                if '' not in ptt_title_groups:
                                    ptt_title_groups[''] = []
                                ptt_title_groups[''].append(clean_content)
                
                # 合併 PTT 文檔：相同標題的留言用 | 合併
                merged_ptt_history = []
                for title, contents in ptt_title_groups.items():
                    if title:
                        if len(contents) > 1:
                            merged_content = f"標題：{title}\n留言內容：{'|'.join(contents)}"
                        else:
                            merged_content = f"標題：{title}\n留言內容：{contents[0]}"
                    else:
                        # 沒有標題的留言，直接合併
                        merged_content = '|'.join(contents) if len(contents) > 1 else contents[0]
                    
                    # 建立回覆關聯（使用第一個留言的內容）
                    reply_path = []
                    if contents:
                        first_content = contents[0]
                        # 檢查第一個留言是否為回覆
                        if first_content.strip().startswith('@'):
                            path = self.extract_reply_path(first_content, user_name, user_map, target=target)
                            if path:
                                reply_path = path
                    
                    merged_ptt_history.append({
                        "comment_id": str(uuid.uuid4()),
                        "content": merged_content,
                        "platform": "ptt",
                        "date": None,
                        "reply_path": reply_path
                    })
                
                # 處理非 PTT 文檔：正常處理
                all_history = []
                for doc in non_ptt_docs:
                    history = doc.get('pending_history', [])
                    if history:
                        all_history.extend(history)
                
                # 合併所有留言
                final_history = merged_ptt_history + all_history
                
                # 🔥 重要：即使解析後沒有產生留言，如果有舊欄位，也要更新（移除舊欄位）
                has_old_field = any('留言內容' in d for d in docs)
                if not final_history and not has_old_field:
                    # 沒有留言且沒有舊欄位，跳過
                    continue
                elif not final_history and has_old_field:
                    # 沒有留言但有舊欄位，需要更新（移除舊欄位）
                    final_history = []
                
                # 🔥 選擇主文檔（優先選擇有「留言內容」欄位的，因為需要更新）
                # 如果沒有，則選擇有 comments_history 的，最後選擇最新的
                main_doc = None
                # 優先選擇有「留言內容」欄位的文檔（需要更新）
                for doc in docs:
                    if '留言內容' in doc:
                        main_doc = doc
                        break
                # 如果沒有，選擇有 comments_history 的
                if not main_doc:
                    for doc in docs:
                        if doc.get('comments_history'):
                            main_doc = doc
                            break
                # 如果還是沒有，選擇最新的
                if not main_doc:
                    main_doc = max(docs, key=lambda d: d.get('last_updated', datetime.min))
                
                # 🔥 正確邏輯：獲取平台名稱
                # 如果用戶有多個文檔，優先使用 PTT（如果有的話），否則使用主文檔的平台
                if all_ptt_docs:
                    main_doc_platform = "ptt"
                else:
                    main_doc_platform = self.normalize_platform(main_doc.get('platform', '')) if main_doc.get('platform') else "ptt"
                
                # 去重和建立回覆關聯
                has_changes = False
                seen_contents = set()
                unique_history = []
                
                # 🔥 改進去重邏輯：對於 PTT 合併格式，需要特殊處理
                for comment in final_history:
                    content = comment.get('content', '').strip()
                    if not content:
                        continue
                    
                    # 🔥 對於 PTT 合併格式（包含「標題：」和「留言內容：」），提取純內容用於去重
                    comment_platform = comment.get('platform', main_doc_platform)
                    dedup_key = content
                    
                    if comment_platform == "ptt" and "留言內容：" in content:
                        # 提取所有留言內容（| 分隔的所有部分）用於去重
                        content_parts = re.findall(r'留言內容[：:]\s*([^|]+)', content, re.DOTALL)
                        if content_parts:
                            # 使用所有內容部分的組合作為去重鍵
                            dedup_key = "|".join(sorted([p.strip() for p in content_parts]))
                    
                    if dedup_key in seen_contents:
                        continue  # 跳過重複內容
                    seen_contents.add(dedup_key)
                    
                    # 建立回覆關聯（對於 PTT 合併後的內容，需要從原始留言中提取）
                    if not comment.get('reply_path'):
                        # 如果是 PTT 合併格式（包含「標題：」和「留言內容：」），提取第一個留言內容
                        reply_content = content
                        comment_platform = comment.get('platform', main_doc_platform)
                        if comment_platform == "ptt" and "留言內容：" in content:
                            # 提取第一個留言內容（| 分隔前的部分）
                            content_match = re.search(r'留言內容[：:]\s*(.*?)(?=\||$)', content, re.DOTALL)
                            if content_match:
                                reply_content = content_match.group(1).strip()
                        
                        path = self.extract_reply_path(reply_content, user_name, user_map, target=target)
                        if path:
                            comment['reply_path'] = path
                            has_changes = True
                    
                    unique_history.append(comment)
                
                # 判斷是否需要更新
                existing_history = main_doc.get('comments_history', [])
                has_old_field = any('留言內容' in d for d in docs)
                
                needs_update = False
                
                if not existing_history:
                    needs_update = True
                elif len(existing_history) != len(unique_history):
                    needs_update = True
                elif has_changes:
                    needs_update = True
                elif has_old_field:
                    needs_update = True
                else:
                    if unique_history and existing_history:
                        if unique_history[0].get('content') != existing_history[0].get('content'):
                            needs_update = True
                
                if needs_update:
                    if not dry_run:
                        doc_id = main_doc.get("_id")
                        if not doc_id:
                            logger.warning(f"  ⚠️ {user_name}: 主文檔沒有 _id，跳過")
                            error_count += 1
                            continue
                        
                        # 🔥 正確邏輯：標準化平台名稱
                        # 如果用戶有多個文檔，優先使用 PTT（如果有的話），否則使用主文檔的平台
                        if all_ptt_docs:
                            normalized_platform = "ptt"
                        else:
                            main_platform = main_doc.get('platform', '')
                            normalized_platform = self.normalize_platform(main_platform) if main_platform else "ptt"
                        
                        updates.append(UpdateOne(
                            {"_id": doc_id},
                            {
                                "$set": {
                                    "comments_history": unique_history,
                                    "platform": normalized_platform,
                                    "last_updated": datetime.utcnow()
                                },
                                "$unset": {
                                    "留言內容": "",
                                    "last_analyzer": ""
                                }
                            }
                        ))
                        
                        # 注意：其他重複文檔暫時保留，可之後使用 merge_duplicate_docs.py 腳本處理
                    else:
                        logger.info(f"  🔍 {user_name}: 試運行模式，將更新 comments_history")
                        # 收集詳細資訊供 JSON 輸出
                        old_platform = main_doc.get('platform', '')
                        normalized_platform = self.normalize_platform(old_platform)
                        dry_run_details.append({
                            "user_name": user_name,
                            "old_platform": old_platform,
                            "new_platform": normalized_platform,
                            "old_comments_count": len(existing_history) if existing_history else 0,
                            "new_comments_count": len(unique_history),
                            "has_old_field": has_old_field,
                            "comments_history_sample": unique_history[:3] if unique_history else [],
                            "all_comments_count": len(unique_history)
                        })
                    
                    migrated_count += 1
                    
            except Exception as e:
                logger.error(f"  ❌ {user_name}: 階段二關聯失敗: {e}")
                import traceback
                logger.error(traceback.format_exc())
                error_count += 1
                continue
        
        logger.info(f"  ✅ 階段二完成: {migrated_count} 個用戶需要更新")
        
        # --- 階段三：寫入資料庫 ---
        if updates and not dry_run:
            logger.info(f"  💾 階段三：正在寫入 {len(updates)} 筆資料...")
            try:
                batch_size = 500
                total_modified = 0
                for i in range(0, len(updates), batch_size):
                    batch = updates[i:i + batch_size]
                    result = self.collection.bulk_write(batch, ordered=False)
                    total_modified += result.modified_count
                    logger.info(f"  📊 批次 {i//batch_size + 1}: 已更新 {result.modified_count} 個文檔")
                logger.info(f"  ✅ 總共更新 {total_modified} 個文檔")
            except BulkWriteError as e:
                logger.error(f"  ❌ 寫入失敗: {e}")
                error_count += len(updates)
        
        result = {
            'target': target,
            'target_type': target_type,
            'total': len(all_docs),
            'migrated': migrated_count,
            'skipped': skipped_count,
            'errors': error_count,
            'updates_queued': len(updates) if not dry_run else 0
        }
        
        # 如果是 dry-run 模式，添加詳細資訊
        if dry_run:
            result['dry_run_details'] = dry_run_details
        
        logger.info(f"  📊 {target} 遷移完成: 總數={result['total']}, 已遷移={result['migrated']}, 跳過={result['skipped']}, 錯誤={result['errors']}")
        
        return result
    
    def migrate_remaining_docs(self, dry_run: bool = False) -> Dict[str, Any]:
        """
        遷移所有仍有「留言內容」欄位的文檔（不限 target）
        
        Args:
            dry_run: 是否為試運行
            
        Returns:
            Dict[str, Any]: 遷移結果統計
        """
        logger.info("🔄 開始掃描並遷移所有仍有「留言內容」欄位的文檔...")
        
        # 查詢所有仍有「留言內容」欄位的文檔
        query = {'留言內容': {'$exists': True}}
        all_docs = list(self.collection.find(query))
        logger.info(f"  📊 找到 {len(all_docs)} 個仍有「留言內容」欄位的文檔")
        
        if not all_docs:
            logger.info("  ✅ 沒有需要遷移的文檔")
            return {
                'total': 0,
                'migrated': 0,
                'skipped': 0,
                'errors': 0
            }
        
        # 按 target 和 target_type 分組處理
        docs_by_target = defaultdict(lambda: defaultdict(list))
        for doc in all_docs:
            target = doc.get('target', '')
            target_type = doc.get('target_type', 'legislator')
            if target:
                docs_by_target[target][target_type].append(doc)
        
        logger.info(f"  📊 分組完成: {len(docs_by_target)} 個目標")
        
        # 對每個目標執行遷移
        total_migrated = 0
        total_skipped = 0
        total_errors = 0
        
        for target, types_dict in docs_by_target.items():
            for target_type, docs in types_dict.items():
                logger.info(f"  🔄 處理 {target} ({target_type}): {len(docs)} 個文檔")
                # 使用現有的 migrate_target 邏輯
                result = self.migrate_target(target, target_type, dry_run)
                total_migrated += result['migrated']
                total_skipped += result['skipped']
                total_errors += result['errors']
        
        return {
            'total': len(all_docs),
            'migrated': total_migrated,
            'skipped': total_skipped,
            'errors': total_errors
        }
    
    def migrate_all(self, target_type: str = None, dry_run: bool = False) -> Dict[str, Any]:
        """
        遷移所有目標的資料
        
        Args:
            target_type: 目標類型（None 表示遷移所有類型）
            dry_run: 是否為試運行
            
        Returns:
            Dict[str, Any]: 遷移結果統計
        """
        if target_type:
            logger.info(f"🚀 開始遷移所有 {target_type} 的留言歷史...")
            pipeline = [
                {'$match': {'target_type': target_type}},
                {'$group': {'_id': '$target'}}
            ]
            pipeline_results = list(self.collection.aggregate(pipeline))
            targets = [doc['_id'] for doc in pipeline_results if doc.get('_id')]
            logger.info(f"  📋 找到 {len(targets)} 個目標: {targets}")
            targets_by_type = None
        else:
            logger.info(f"🚀 開始遷移所有 target_type 的留言歷史...")
            pipeline = [
                {'$group': {'_id': {'target': '$target', 'target_type': '$target_type'}}}
            ]
            pipeline_results = list(self.collection.aggregate(pipeline))
            
            targets_by_type = {}
            for doc in pipeline_results:
                doc_id = doc.get('_id', {})
                if isinstance(doc_id, dict):
                    tt = doc_id.get('target_type')
                    target = doc_id.get('target')
                else:
                    tt = None
                    target = doc_id
                
                if not tt or not target:
                    continue
                
                if tt not in targets_by_type:
                    targets_by_type[tt] = []
                if target not in targets_by_type[tt]:
                    targets_by_type[tt].append(target)
            
            logger.info(f"  📋 找到以下 target_type 的目標:")
            for tt, targets_list in targets_by_type.items():
                logger.info(f"    - {tt}: {len(targets_list)} 個目標")
            targets = None
        
        all_results = []
        total_migrated = 0
        total_skipped = 0
        total_errors = 0
        
        if target_type:
            for target in targets:
                result = self.migrate_target(target, target_type, dry_run)
                all_results.append(result)
                total_migrated += result['migrated']
                total_skipped += result['skipped']
                total_errors += result.get('errors', 0)
        else:
            for tt, targets_list in targets_by_type.items():
                logger.info(f"  🔄 開始遷移 {tt} 類型...")
                for target in targets_list:
                    result = self.migrate_target(target, tt, dry_run)
                    result['target_type'] = tt
                    all_results.append(result)
                    total_migrated += result['migrated']
                    total_skipped += result['skipped']
                    total_errors += result.get('errors', 0)
        
        summary = {
            'target_type': target_type or 'all',
            'total_targets': len(pipeline_results) if target_type else sum(len(t) for t in targets_by_type.values()),
            'total_migrated': total_migrated,
            'total_skipped': total_skipped,
            'total_errors': total_errors,
            'details': all_results
        }
        
        if target_type:
            logger.info(f"🎉 所有 {target_type} 遷移完成!")
        else:
            logger.info(f"🎉 所有 target_type 遷移完成!")
        logger.info(f"  📊 總計: 已遷移={total_migrated}, 跳過={total_skipped}, 錯誤={total_errors}")
        
        return summary
    
    def close(self):
        """關閉 MongoDB 連接"""
        if self.client:
            self.client.close()
            logger.info("🔌 MongoDB連接已關閉")


def main():
    """主函數"""
    import argparse
    
    parser = argparse.ArgumentParser(description='將 MongoDB 舊格式資料遷移到 comments_history 格式')
    parser.add_argument('--target', type=str, help='指定目標名稱')
    parser.add_argument('--target-type', type=str, default=None,
                       choices=['legislator', 'politician', 'event'],
                       help='目標類型（可選: legislator, politician, event。預設: None，表示所有類型）')
    parser.add_argument('--all', action='store_true', help='遷移所有目標')
    parser.add_argument('--fix-remaining', action='store_true', help='掃描並遷移所有仍有「留言內容」欄位的文檔（不限 target）')
    parser.add_argument('--dry-run', action='store_true', help='試運行模式（不實際更新資料庫）')
    parser.add_argument('--mongo-uri', type=str, default=MONGO_URI,
                       help=f'MongoDB 連接 URI（預設: {MONGO_URI}）')
    parser.add_argument('--db-name', type=str, default=DB_NAME,
                       help=f'資料庫名稱（預設: {DB_NAME}）')
    
    args = parser.parse_args()
    
    migrator = OldDataMigrator(args.mongo_uri, args.db_name)
    
    try:
        if args.fix_remaining:
            result = migrator.migrate_remaining_docs(args.dry_run)
            logger.info(f"📊 遷移完成: 總數={result['total']}, 已遷移={result['migrated']}, 跳過={result['skipped']}, 錯誤={result['errors']}")
        elif args.all:
            result = migrator.migrate_all(args.target_type, args.dry_run)
        elif args.target:
            if args.target_type:
                result = migrator.migrate_target(args.target, args.target_type, args.dry_run)
            else:
                logger.info(f"🔍 未指定 --target-type，嘗試自動判斷 {args.target} 的類型...")
                test_doc = migrator.collection.find_one({"target": args.target, "target_type": "legislator"})
                if test_doc:
                    logger.info(f"  ✅ 判斷為 legislator")
                    result = migrator.migrate_target(args.target, "legislator", args.dry_run)
                else:
                    test_doc = migrator.collection.find_one({"target": args.target, "target_type": "politician"})
                    if test_doc:
                        logger.info(f"  ✅ 判斷為 politician")
                        result = migrator.migrate_target(args.target, "politician", args.dry_run)
                    else:
                        test_doc = migrator.collection.find_one({"target": args.target, "target_type": "event"})
                        if test_doc:
                            logger.info(f"  ✅ 判斷為 event")
                            result = migrator.migrate_target(args.target, "event", args.dry_run)
                        else:
                            logger.error(f"❌ 找不到目標 {args.target}，請明確指定 --target-type")
                            return 1
        else:
            logger.error("❌ 請指定 --target 或 --all")
            return 1
        
        # 如果是 dry-run 模式，將結果輸出到 JSON 檔案
        if args.dry_run and result:
            import json
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            output_file = f'migrate_dry_run_result_{timestamp}.json'
            
            # 確保結果可以被 JSON 序列化
            def json_serial(obj):
                """JSON serializer for objects not serializable by default json code"""
                if isinstance(obj, datetime):
                    return obj.isoformat()
                raise TypeError(f"Type {type(obj)} not serializable")
            
            with open(output_file, 'w', encoding='utf-8') as f:
                json.dump(result, f, ensure_ascii=False, indent=2, default=json_serial)
            
            logger.info(f"📄 Dry-run 結果已保存到: {output_file}")
        
        return 0
        
    except Exception as e:
        logger.error(f"❌ 遷移失敗: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return 1
    
    finally:
        migrator.close()


if __name__ == '__main__':
    sys.exit(main())

