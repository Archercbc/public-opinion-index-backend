#!/usr/bin/env python3
"""
用戶留言資料處理工具

功能：
1. 從 alldata 讀取已合併的原始資料
2. 統整每個用戶的留言內容，處理時間格式
3. 生成用戶留言統整結果，儲存至 cls_data/all_user_data_parsed2 目錄

用法：
python user_data_processor.py
"""

import os
import sys
import json
import logging
import re
from datetime import datetime
from collections import defaultdict, Counter

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('user_data_processor.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('user_data_processor')

# 設定路徑
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ALLDATA_DIR = os.path.join(CURRENT_DIR, 'alldata')
OUTPUT_DIR = os.path.join(CURRENT_DIR, 'cls_data')
USER_DATA_OUTPUT = os.path.join(OUTPUT_DIR, 'all_user_data_parsed2')
USER_CLS_DIR = os.path.join(CURRENT_DIR, 'user_cls')

# 確保輸出目錄存在
os.makedirs(USER_DATA_OUTPUT, exist_ok=True)
os.makedirs(USER_CLS_DIR, exist_ok=True)

# 日期解析相關的正則表達式
DATE_PATTERNS = [
    (re.compile(r'(\d{4})[/-](\d{1,2})[/-](\d{1,2})'), '%Y-%m-%d'),  # 標準日期格式: 2023-05-15, 2023/05/15
    (re.compile(r'(\d{1,2})[/-](\d{1,2})[/-](\d{4})'), '%d-%m-%Y'),  # 日/月/年格式: 15-05-2023, 15/05/2023
]

def parse_date(date_str):
    """解析不同格式的日期字串為統一的日期物件"""
    if not date_str:
        return None
    
    # 嘗試直接解析標準格式
    try:
        return datetime.strptime(date_str, '%Y-%m-%d')
    except ValueError:
        pass
    
    # 嘗試解析其他可能的格式
    for pattern, fmt in DATE_PATTERNS:
        match = pattern.search(date_str)
        if match:
            try:
                if fmt == '%Y-%m-%d':
                    year, month, day = match.groups()
                else:  # '%d-%m-%Y'
                    day, month, year = match.groups()
                
                year = int(year)
                month = int(month)
                day = int(day)
                
                # 簡單的日期驗證
                if 1 <= month <= 12 and 1 <= day <= 31:
                    return datetime(year, month, day)
            except (ValueError, TypeError):
                pass
    
    # 無法解析，返回None
    return None

def consolidate_comments_from_files_by_user_parsed():
    """
    從本地資料夾中讀取每個立委的 JSON 檔案，
    然後針對每個立委，將其所有用戶的留言標題、內容、情感標籤和情緒統整為
    一個包含多個留言字典的列表。
    """
    # 最終輸出數據結構：
    # { "立委姓名": { "用戶ID": { "comments": [ { "標題": "...", "留言內容": "...", "情感標籤": "...", "情緒": "..." }, ... ] } } }
    consolidated_output_for_all = {}

    if not os.path.exists(ALLDATA_DIR):
        logger.error(f"錯誤：找不到資料夾 {ALLDATA_DIR}。請檢查路徑。")
        return {}

    # 遍歷資料夾中的所有 JSON 檔案
    for filename in os.listdir(ALLDATA_DIR):
        if filename.endswith('.json'):
            file_path = os.path.join(ALLDATA_DIR, filename)
            legislator_name = os.path.splitext(filename)[0]

            logger.info(f"正在處理立委檔案：{filename} (立委: {legislator_name})...")

            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    comments_list = json.load(f)
            except json.JSONDecodeError:
                logger.warning(f"警告：檔案 {filename} 格式錯誤，跳過。")
                continue
            except Exception as e:
                logger.error(f"讀取檔案 {filename} 時發生錯誤: {e}，跳過。")
                continue

            # 儲存當前立委下各用戶的留言列表
            user_comments_for_legislator = defaultdict(lambda: {"comments": []})

            # 處理每條留言
            for comment in comments_list:
                # 確保有用戶字段
                user = comment.get('用戶')
                if not user:
                    user = comment.get('user')
                    if not user:
                        continue

                # 構建留言字典
                comment_dict = {
                    "標題": comment.get('標題') or comment.get('title') or "",
                    "留言內容": comment.get('留言內容') or comment.get('content') or "",
                    "情感標籤": comment.get('情感標籤') or "",
                    "情緒": comment.get('情緒') or "",
                    "日期": comment.get('日期') or comment.get('date') or "",
                    "source": comment.get('source') or ""
                }

                # 合併上文留言到標題
                上文留言 = comment.get('上文留言', '')
                if 上文留言 and 上文留言.strip():
                    if comment_dict["標題"]:
                        comment_dict["標題"] = f"{comment_dict['標題']} | 上文: {上文留言}"

                # 添加到用戶的留言列表
                user_comments_for_legislator[user]["comments"].append(comment_dict)

            # 將處理好的用戶留言添加到總輸出中
            consolidated_output_for_all[legislator_name] = user_comments_for_legislator
            logger.info(f"成功處理 {legislator_name} 的資料，共 {len(user_comments_for_legislator)} 個用戶")

    return consolidated_output_for_all

def save_consolidated_comments_by_user_parsed(consolidated_data):
    """將整合後的用戶留言資料保存到檔案中"""
    # 統計所有用戶數量
    all_users_count = 0
    all_users_info = {}
    
    # 遍歷所有立委的資料
    for legislator_name, user_data in consolidated_data.items():
        # 輸出檔案路徑
        output_path = os.path.join(USER_DATA_OUTPUT, f"{legislator_name}_user.json")
        
        # 寫入檔案
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(user_data, f, ensure_ascii=False, indent=2)
        
        user_count = len(user_data)
        all_users_count += user_count
        all_users_info[legislator_name] = user_count
        
        logger.info(f"已保存 {legislator_name} 的用戶資料，共 {user_count} 個用戶")
    
    # 保存用戶總覽資訊
    summary_path = os.path.join(USER_DATA_OUTPUT, "all_users_summary.json")
    with open(summary_path, 'w', encoding='utf-8') as f:
        summary = {
            "total_users": all_users_count,
            "legislators_info": all_users_info,
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        json.dump(summary, f, ensure_ascii=False, indent=2)
    
    logger.info(f"已保存用戶總覽資訊，共 {all_users_count} 個用戶")

def process_all_legislators():
    """處理所有立委的用戶資料"""
    # 1. 統整用戶留言資料
    logger.info("開始統整用戶留言資料...")
    consolidated_data = consolidate_comments_from_files_by_user_parsed()
    if not consolidated_data:
        logger.error("統整用戶留言資料失敗")
        return False
    
    # 2. 保存統整後的用戶留言資料
    logger.info("開始保存統整後的用戶留言資料...")
    save_consolidated_comments_by_user_parsed(consolidated_data)
    
    logger.info("用戶留言資料處理完成")
    return True

def main():
    """主函數"""
    print("\n===== 用戶留言資料處理工具 =====\n")
    print("本工具從 alldata 讀取已合併的原始資料，統整用戶留言並儲存結果到 cls_data/all_user_data_parsed2 目錄。")
    print("\n處理中，請稍候...")
    
    # 執行用戶留言資料處理
    if process_all_legislators():
        print("\n處理完成！資料已儲存到 cls_data/all_user_data_parsed2 目錄")
    else:
        print("\n處理過程中發生錯誤，請查看日誌檔案")

if __name__ == "__main__":
    main()
