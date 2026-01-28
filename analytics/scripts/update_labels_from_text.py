#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
根據文字輸入更新 CSV 標籤腳本

功能：
1. 讀取用戶輸入的文字（格式：@用戶名：標籤（說明））
2. 根據用戶名在 CSV 中找到對應的資料
3. 更新該筆資料的情感標籤
4. 如果標籤是 UNKNOWN，則移除該筆資料
"""

import sys
import csv
import re
import logging
import os
from pathlib import Path
from typing import List, Dict, Tuple

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)


def parse_input_text(text: str) -> List[Dict[str, str]]:
    """
    解析輸入文字，提取用戶名和標籤
    
    格式：@用戶名：標籤（說明）
    或：用戶名：標籤（說明）
    
    Returns:
        List[Dict]: [{"username": "...", "label": "...", "note": "..."}]
    """
    entries = []
    
    # 按行分割
    lines = text.strip().split('\n')
    
    for line in lines:
        line = line.strip()
        if not line:
            continue
        
        # 匹配格式：@用戶名：標籤（說明）或 用戶名：標籤（說明）
        # 移除開頭的 @ 符號（如果有的話）
        line = line.lstrip('@')
        
        # 匹配：用戶名：標籤（說明）
        match = re.match(r'^(.+?)：(.+?)（(.+?)）$', line)
        if match:
            username = match.group(1).strip()
            label = match.group(2).strip()
            note = match.group(3).strip()
            
            entries.append({
                'username': username,
                'label': label,
                'note': note
            })
        else:
            # 嘗試匹配沒有說明的格式：用戶名：標籤
            match2 = re.match(r'^(.+?)：(.+?)$', line)
            if match2:
                username = match2.group(1).strip()
                label = match2.group(2).strip()
                
                entries.append({
                    'username': username,
                    'label': label,
                    'note': ''
                })
            else:
                logger.warning(f"無法解析行：{line}")
    
    return entries


def update_csv_labels(csv_path: str, updates: List[Dict[str, str]], 
                      output_path: str = None) -> Tuple[int, int]:
    """
    更新 CSV 標籤
    
    Args:
        csv_path: 輸入 CSV 路徑
        updates: 更新列表 [{"username": "...", "label": "...", "note": "..."}]
        output_path: 輸出 CSV 路徑（如果為 None，則覆蓋原文件）
    
    Returns:
        Tuple[int, int]: (更新數量, 移除數量)
    """
    if output_path is None:
        output_path = csv_path
    
    # 建立用戶名到標籤的映射（同時記錄帶 @ 和不帶 @ 的版本）
    username_to_label = {}
    for update in updates:
        username = update['username']
        label = update['label']
        
        # 標籤映射：支持罷免 -> NEGATIVE, 反對罷免 -> POSITIVE
        if '支持罷免' in label:
            mapped_label = 'NEGATIVE'
        elif '反對罷免' in label:
            mapped_label = 'POSITIVE'
        elif label.upper() == 'UNKNOWN':
            mapped_label = 'UNKNOWN'
        else:
            # 嘗試直接使用標籤
            mapped_label = label.upper()
        
        # 同時記錄帶 @ 和不帶 @ 的版本，確保匹配
        username_clean = username.lstrip('@')
        username_to_label[username_clean] = mapped_label
        if username != username_clean:
            username_to_label[username] = mapped_label  # 也記錄帶 @ 的版本
    
    logger.info(f"建立 {len(set(u.lstrip('@') for u in username_to_label.keys()))} 個唯一用戶名映射")
    logger.debug(f"映射列表：{list(username_to_label.keys())[:10]}...")  # 只顯示前10個
    
    # 讀取 CSV（直接操作原始文本行，保持所有格式不變，包括雙引號）
    updated_count = 0
    removed_count = 0
    
    try:
        # 讀取原始 CSV 文件的所有行（作為字符串，保持原始格式）
        with open(csv_path, 'r', encoding='utf-8-sig', newline='') as f:
            all_lines = f.readlines()
        
        if not all_lines:
            logger.error("CSV 文件為空")
            return 0, 0
        
        # 解析標題行獲取欄位名稱和索引
        header_line = all_lines[0].rstrip('\r\n')
        fieldnames = list(csv.reader([header_line]))[0]
            
        if not fieldnames:
            logger.error("CSV 文件沒有標題行")
            return 0, 0
        
        # 確認有必要的欄位索引
        username_col_idx = None
        label_col_idx = None
        
        # CSV 格式：用戶名稱,留言內容,上下文,,,人工修正後情感標籤
        # 尋找用戶名欄位索引（第一欄應該是「用戶名稱」）
        for idx, col in enumerate(fieldnames):
            if '用戶' in col or 'user' in col.lower():
                username_col_idx = idx
                break
        
        # 如果沒找到，使用第一欄
        if username_col_idx is None and fieldnames:
            username_col_idx = 0
        
        # 尋找標籤欄位索引（「人工修正後情感標籤」）
        for idx, col in enumerate(fieldnames):
            if '標籤' in col or 'label' in col.lower() or '情感' in col:
                label_col_idx = idx
                break
        
        # 如果沒找到，使用最後一個非空欄位
        if label_col_idx is None and fieldnames:
            for idx in range(len(fieldnames) - 1, -1, -1):
                if fieldnames[idx].strip():
                    label_col_idx = idx
                    break
        
        if username_col_idx is None:
            logger.error("找不到用戶名欄位")
            logger.info(f"可用欄位：{fieldnames}")
            return 0, 0
        
        if label_col_idx is None:
            logger.error("找不到標籤欄位")
            logger.info(f"可用欄位：{fieldnames}")
            return 0, 0
        
        logger.info(f"使用欄位：用戶名索引={username_col_idx} ({fieldnames[username_col_idx]}), 標籤索引={label_col_idx} ({fieldnames[label_col_idx]})")
        
        # 處理每一行（跳過標題行）
        output_lines = [all_lines[0]]  # 保留原始標題行
        
        for line_idx, line in enumerate(all_lines[1:], start=1):
            original_line = line.rstrip('\r\n')  # 保留原始換行符
            
            # 解析這一行（使用 csv.reader 正確處理引號）
            try:
                row_values = list(csv.reader([original_line]))[0]
            except Exception as e:
                logger.warning(f"第 {line_idx + 1} 行解析失敗，跳過: {e}")
                output_lines.append(line)  # 保留原始行
                continue
            
            # 確保有足夠的欄位
            while len(row_values) < len(fieldnames):
                row_values.append('')
            
            # 獲取用戶名（只對用戶名進行 strip，不影響其他欄位）
            username = ''
            if username_col_idx < len(row_values):
                username = str(row_values[username_col_idx]).strip()
            
            if not username:
                # 如果沒有用戶名，直接保留該行（不更新）
                output_lines.append(line)
                continue
            
            # 移除 @ 符號（如果有的話）
            username_clean = username.lstrip('@')
            
            # 檢查是否需要更新（只檢查名單中的用戶）
            update_label = None
            if username_clean in username_to_label:
                update_label = username_to_label[username_clean]
            elif username in username_to_label:
                update_label = username_to_label[username]
            
            if update_label:
                # 找到需要更新的用戶（只在名單中的用戶）
                # 如果是 UNKNOWN，移除該筆資料
                if update_label == 'UNKNOWN':
                    removed_count += 1
                    logger.info(f"✅ 移除：{username} (UNKNOWN)")
                    continue  # 不加入 output_lines，即移除
                
                # 更新標籤（只更新標籤欄位，其他欄位保持原樣）
                old_label = row_values[label_col_idx] if label_col_idx < len(row_values) else ''
                # 只有當標籤不同時才更新
                if old_label != update_label:
                    # 只修改標籤欄位的值
                    row_values[label_col_idx] = update_label
                    updated_count += 1
                    logger.info(f"✅ 更新：{username} {old_label} -> {update_label}")
                    
                    # 重新組裝行，保持原始格式（包括引號）
                    # 使用 csv.writer 重新寫入，使用 QUOTE_ALL 確保所有欄位都有引號（與原始格式一致）
                    import io
                    output_buffer = io.StringIO()
                    writer = csv.writer(output_buffer, quoting=csv.QUOTE_ALL, lineterminator='')
                    writer.writerow(row_values)
                    new_line = output_buffer.getvalue()
                    # 恢復原始換行符
                    if line.endswith('\r\n'):
                        new_line += '\r\n'
                    elif line.endswith('\n'):
                        new_line += '\n'
                    output_lines.append(new_line)
                else:
                    logger.debug(f"⏭️  跳過：{username} 標籤已是 {update_label}，無需更新")
                    output_lines.append(line)  # 保持原始行
            else:
                # 不在更新名單中，保持原樣
                output_lines.append(line)
        
        # 寫回 CSV（保持所有原始格式，包括雙引號）
        with open(output_path, 'w', encoding='utf-8-sig', newline='') as f:
            f.writelines(output_lines)
        
        logger.info(f"✅ 更新完成：更新 {updated_count} 筆，移除 {removed_count} 筆")
        logger.info(f"   輸出文件：{output_path}")
        
        return updated_count, removed_count
        
    except Exception as e:
        logger.error(f"❌ 更新失敗: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return 0, 0


def main():
    """主函數"""
    import argparse
    
    parser = argparse.ArgumentParser(description="根據文字輸入更新 CSV 標籤")
    parser.add_argument(
        "--csv",
        type=str,
        default="analytics/outputs/training_data/train_data_20260128_131051.csv",
        help="CSV 文件路徑"
    )
    parser.add_argument(
        "--input",
        type=str,
        help="輸入文字（如果為空，則從標準輸入讀取）"
    )
    parser.add_argument(
        "--input-file",
        type=str,
        help="從文件讀取輸入文字"
    )
    parser.add_argument(
        "--output",
        type=str,
        help="輸出 CSV 路徑（如果為空，則覆蓋原文件）"
    )
    
    args = parser.parse_args()
    
    # 讀取輸入文字
    if args.input_file:
        # 處理相對路徑和絕對路徑
        input_file_path = Path(args.input_file)
        
        # 如果文件不存在，嘗試從不同位置查找
        if not input_file_path.exists():
            script_dir = Path(__file__).parent
            possible_paths = [
                script_dir / args.input_file,  # 相對於腳本目錄
                Path.cwd() / args.input_file,  # 相對於當前目錄
                Path(args.input_file)  # 原始路徑
            ]
            
            found = False
            for path in possible_paths:
                if path.exists():
                    input_file_path = path
                    found = True
                    break
            
            if not found:
                logger.error(f"❌ 找不到輸入文件：{args.input_file}")
                logger.info(f"   嘗試的路徑：")
                for path in possible_paths:
                    logger.info(f"     - {path} (存在: {path.exists()})")
                return 1
        
        with open(input_file_path, 'r', encoding='utf-8') as f:
            input_text = f.read()
        logger.info(f"✅ 從文件讀取：{input_file_path}")
    elif args.input:
        input_text = args.input
    else:
        # 從標準輸入讀取
        logger.info("請輸入文字（格式：@用戶名：標籤（說明）），輸入完成後按 Ctrl+D (Linux/Mac) 或 Ctrl+Z (Windows)：")
        input_text = sys.stdin.read()
    
    # 解析輸入文字
    logger.info("解析輸入文字...")
    updates = parse_input_text(input_text)
    
    if not updates:
        logger.error("❌ 未解析到任何更新項目")
        return 1
    
    logger.info(f"✅ 解析到 {len(updates)} 個更新項目")
    
    # 顯示解析結果
    for update in updates:
        logger.info(f"  {update['username']}: {update['label']}")
    
    # 更新 CSV
    logger.info(f"\n更新 CSV：{args.csv}")
    updated_count, removed_count = update_csv_labels(
        args.csv,
        updates,
        args.output
    )
    
    logger.info(f"\n✅ 處理完成：更新 {updated_count} 筆，移除 {removed_count} 筆")
    
    return 0


if __name__ == "__main__":
    exit(main())
