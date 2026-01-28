#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
訓練數據清理工具

功能：
1. 提取「標題」內容與「[類別] 標題 : 留言」格式到上下文欄位
2. 針對 [新聞] 格式，自動切割最後一個冒號之後的內容作為留言
3. 合併重複的標題內容與同一用戶的多行留言
"""

import csv
import re
import logging
from pathlib import Path
from typing import Dict, List, Tuple, Optional
from datetime import datetime

# 設置日誌 (修正了之前提到的 INFO 大小寫問題)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)


def extract_title_to_context(message: str) -> Tuple[str, str]:
    """
    提取標題內容到上下文，並從留言內容中移除
    特別處理格式：[新聞] 34：0！罷免陳超明... : 真正的留言內容
    """
    if not message:
        return message, ''
    
    extracted_titles = []
    cleaned_message = message

    # --- 1. 處理 [新聞/討論] 標題 : 留言 格式 (優先處理) ---
    # 邏輯：如果以 [ 開頭，且包含冒號，則取最後一個冒號分割
    if cleaned_message.startswith('[') and (':' in cleaned_message or '：' in cleaned_message):
        # Regex 解釋：^(.*) 會貪婪匹配到最後一個冒號 [:：]
        # group(1) 是標題，group(2) 是最後一個冒號後的留言
        news_match = re.match(r'^(.*)[:：]\s*(.*)$', cleaned_message)
        if news_match:
            title_part = news_match.group(1).strip()
            comment_part = news_match.group(2).strip()
            if title_part and comment_part:
                extracted_titles.append(title_part)
                cleaned_message = comment_part

    # --- 2. 處理傳統「標題:」關鍵字格式 ---
    # 模式1：標題[:：]...（匹配到逗號、句號、換行或結尾）
    pattern1 = r'標題[:：]\s*([^，,。\n]+?)(?=[，,。\n]|$)'
    matches1 = re.finditer(pattern1, cleaned_message)
    for match in matches1:
        title_content = match.group(1).strip()
        if title_content:
            extracted_titles.append(title_content)
            cleaned_message = cleaned_message.replace(match.group(0), '', 1)
    
    # 模式2：標題[...] 或 標題【...】
    pattern2 = r'標題[\[【]\s*([^\]]+?)[\]】]'
    matches2 = re.finditer(pattern2, cleaned_message)
    for match in matches2:
        title_content = match.group(1).strip()
        if title_content:
            extracted_titles.append(title_content)
            cleaned_message = cleaned_message.replace(match.group(0), '', 1)
    
    # 清理留言中殘留的多餘空格
    cleaned_message = re.sub(r'\s+', ' ', cleaned_message).strip()
    
    # --- 3. 合併與去重標題 ---
    unique_titles = []
    seen_titles = set()
    for title in extracted_titles:
        normalized = re.sub(r'\s+', ' ', title).strip()
        if normalized and normalized not in seen_titles:
            unique_titles.append(normalized)
            seen_titles.add(normalized)
    
    context = '，'.join(unique_titles) if unique_titles else ''
    return cleaned_message, context


def merge_duplicate_titles(context: str) -> str:
    """合併重複的標題內容"""
    if not context:
        return context
    
    # 統一將所有標題內容提取出來
    title_pattern = r'標題[:：]\s*([^，,。\n]+)'
    matches = re.findall(title_pattern, context)
    
    # 如果是用 [新聞] 格式提取的，可能不含「標題:」字眼，直接處理全句
    if not matches and '[' in context:
        return context

    unique_titles = []
    seen_contents = set()
    
    for title_content in (matches if matches else [context]):
        normalized = title_content.strip()
        if normalized and normalized not in seen_contents:
            unique_titles.append(normalized)
            seen_contents.add(normalized)
    
    if not unique_titles: return context
    return '，'.join([f'標題：{t}' if '：' not in t and '[' not in t else t for t in unique_titles])


def merge_multiline_content(content: str) -> str:
    """合併多行內容為單行"""
    if not content: return ''
    return re.sub(r'\s+', ' ', content.replace('\n', ' ').replace('\r', ' ')).strip()


def process_csv_row(row: Dict[str, str]) -> Dict[str, str]:
    """處理單行 CSV 數據"""
    username = row.get('用戶名', '').strip()
    message = row.get('留言內容', '').strip()
    original_context = row.get('上下文', '').strip()
    label = row.get('人工修正後情感標籤', '').strip()
    
    message = merge_multiline_content(message)
    cleaned_message, extracted_title = extract_title_to_context(message)
    
    combined_context = original_context
    if extracted_title:
        combined_context = f'{combined_context}，{extracted_title}' if combined_context else extracted_title
    
    if combined_context:
        combined_context = merge_duplicate_titles(combined_context)
    
    return {
        '用戶名': username,
        '留言內容': cleaned_message,
        '上下文': combined_context,
        '人工修正後情感標籤': label
    }


def merge_same_user_rows(rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """合併同一用戶的多行留言"""
    user_data = {}
    for row in rows:
        username = row.get('用戶名', '').strip()
        if not username: continue
        
        if username not in user_data:
            user_data[username] = {'messages': [], 'contexts': [], 'label': row.get('人工修正後情感標籤', '')}
        
        if row['留言內容']: user_data[username]['messages'].append(row['留言內容'])
        if row['上下文']: user_data[username]['contexts'].append(row['上下文'])
        if row['人工修正後情感標籤']: user_data[username]['label'] = row['人工修正後情感標籤']
    
    merged_rows = []
    for username, data in user_data.items():
        unique_contexts = list(dict.fromkeys(data['contexts'])) # 去重
        merged_rows.append({
            '用戶名': username,
            '留言內容': ' '.join(data['messages']).strip(),
            '上下文': '，'.join(unique_contexts),
            '人工修正後情感標籤': data['label']
        })
    return merged_rows


def clean_training_data(input_path: Path, output_path: Optional[Path] = None) -> Path:
    logger.info("=" * 60)
    logger.info(f"🚀 開始清理: {input_path.name}")
    
    if not input_path.exists():
        raise FileNotFoundError(f"找不到文件: {input_path}")
    
    rows = []
    with open(input_path, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    
    processed_rows = [process_csv_row(row) for row in rows]
    merged_rows = merge_same_user_rows(processed_rows)
    
    if output_path is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = input_path.parent / f"{input_path.stem}_cleaned_{timestamp}.csv"
    
    with open(output_path, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['用戶名', '留言內容', '上下文', '人工修正後情感標籤'])
        writer.writeheader()
        writer.writerows(merged_rows)
    
    logger.info(f"✅ 清理完成！存檔至: {output_path.name}")
    logger.info(f"📊 數據統計: 原始 {len(rows)} 行 -> 合併後 {len(merged_rows)} 行")
    return output_path


def main():
    import sys
    if len(sys.argv) < 2:
        print("Usage: python clean_training_data.py <input_csv>")
        sys.exit(1)
    
    input_path = Path(sys.argv[1])
    # 自動定位路徑邏輯
    if not input_path.is_absolute():
        script_dir = Path(__file__).resolve().parent
        potential_path = script_dir.parent.parent / "outputs" / "test_dataset" / input_path
        input_path = potential_path if potential_path.exists() else input_path

    try:
        clean_training_data(input_path)
    except Exception as e:
        logger.error(f"❌ 錯誤: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()