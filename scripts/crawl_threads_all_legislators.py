#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Threads 全立委爬蟲腳本（新邏輯版本）

功能：
1. 爬取所有立委的 Threads 資料（400天）
2. 支援自定義URL和個人檔案抓取
3. 自動整理生成 Gemini 格式
4. 儲存更新 MongoDB
5. 移入備份檔案

使用方式：
  python backend/scripts/crawl_threads_all_legislators.py
  
  # 使用自定義配置
  python backend/scripts/crawl_threads_all_legislators.py --config custom_config.json
"""

import os
import sys
import json
import logging
import argparse
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
from pathlib import Path

# 添加 backend 目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.dirname(current_dir)
sys.path.insert(0, backend_dir)

# 導入必要的模組
try:
    from crawler.thread_crawler import crawl_threads_all_in_one, crawl_threads_without_login
    from crawler.simple_crawler_manager import SimpleCrawlerManager
    from main import IntelligentSocialMediaAnalyzer
except ImportError as e:
    print(f"❌ 模組導入失敗: {e}")
    sys.exit(1)

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('crawl_threads_all_legislators.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# 預設配置：立委的自定義URL和個人檔案設定
DEFAULT_CONFIG = {
    # 格式：{"立委名稱": {"custom_urls": [...], "profile_username": "@username"}}
    # 範例：
    # "徐巧芯": {
    #     "custom_urls": ["https://www.threads.net/@user/post/123"],
    #     "profile_username": "@hsu_chiaohsin"
    # }
}


def load_config(config_file: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """
    載入配置檔案
    
    參數:
        config_file: 配置檔案路徑（JSON格式）
    
    返回:
        配置字典：{"立委名稱": {"custom_urls": [...], "profile_username": "...", "has_account": true/false}}
    """
    config = DEFAULT_CONFIG.copy()
    
    if config_file and os.path.exists(config_file):
        try:
            with open(config_file, 'r', encoding='utf-8') as f:
                user_config = json.load(f)
                # 如果配置檔案有 "立委配置" 鍵，使用它
                if "立委配置" in user_config:
                    config.update(user_config["立委配置"])
                else:
                    config.update(user_config)
            logger.info(f"✅ 載入自定義配置: {config_file}")
        except Exception as e:
            logger.warning(f"⚠️ 載入配置檔案失敗: {e}，使用預設配置")
    
    return config


def get_all_legislators() -> List[str]:
    """
    從 MongoDB 獲取所有立委列表
    
    返回:
        立委名稱列表
    """
    try:
        from pymongo import MongoClient
        client = MongoClient('mongodb://localhost:27017/')
        db = client['legislator_recall']
        legislators_collection = db['legislators']
        
        legislators = legislators_collection.distinct('name')
        client.close()
        
        logger.info(f"📊 從 MongoDB 載入 {len(legislators)} 位立委")
        return legislators
        
    except Exception as e:
        logger.error(f"❌ 載入立委列表失敗: {e}")
        # 如果 MongoDB 連接失敗，返回空列表或預設列表
        return []


def crawl_threads_for_legislator(
    legislator: str,
    days: int = 400,
    config: Dict[str, Dict[str, Any]] = None,
    base_dir: str = None,
    no_login: bool = False,
    num_threads: int = 4,
    delay_min: float = 15.0,
    delay_max: float = 25.0,
    batch_rest: float = 60.0,
    batch_size: int = 5,
    url_only: bool = False,
    content_only: bool = False,
    ext_driver=None,
    ext_cookies=None
) -> Dict[str, Any]:
    """
    爬取單一立委的 Threads 資料
    
    參數:
        legislator: 立委名稱
        days: 爬取天數
        config: 配置字典（包含自定義URL和個人檔案設定）
        base_dir: 專案根目錄
    
    返回:
        爬取結果字典（包含 has_account 標記）
    """
    logger.info(f"\n{'='*60}")
    logger.info(f"🧵 開始爬取 {legislator} 的 Threads 資料")
    logger.info(f"{'='*60}")
    
    # 計算截止日期
    cutoff_date = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d')
    last_crawled_time = datetime.strptime(cutoff_date, '%Y-%m-%d')
    
    # 獲取該立委的配置
    legislator_config = config.get(legislator, {}) if config else {}
    custom_urls_list = legislator_config.get('custom_urls', None)
    custom_urls_file = legislator_config.get('custom_urls_file', None)
    profile_username = legislator_config.get('profile_username', None)
    has_account = legislator_config.get('has_account', True)  # 預設為 True（有帳號）
    
    # 如果配置中明確標記為沒有帳號，則 has_account = False
    if not profile_username and not custom_urls_list and not custom_urls_file:
        # 如果沒有任何配置，預設為沒有帳號（使用關鍵字搜尋）
        has_account = False
    
    # 如果有自定義URL文件，優先使用
    if custom_urls_file and not os.path.isabs(custom_urls_file):
        # 如果是相對路徑，從專案根目錄開始
        if base_dir:
            custom_urls_file = os.path.join(base_dir, custom_urls_file)
    
    logger.info(f"📋 {legislator} 配置:")
    if has_account:
        logger.info(f"   ✅ 有 Threads 帳號")
        if profile_username:
            logger.info(f"   - 個人檔案: {profile_username}")
        if custom_urls_list:
            logger.info(f"   - 自定義URL列表: {len(custom_urls_list)} 個URL")
        if custom_urls_file:
            logger.info(f"   - 自定義URL文件: {custom_urls_file}")
    else:
        logger.info(f"   ⚠️ 沒有 Threads 帳號（使用關鍵字搜尋，不會計算 modularity）")
    
    try:
        if url_only:
            # 只收集 URL，不爬取內容（第一階段）
            logger.info(f"🔍 {legislator}: 只收集 URL，不爬取內容")
            
            result = crawl_threads_all_in_one(
                name=legislator,
                output_dir=None,
                headless=False,  # 🔥 使用非 headless 模式，顯示瀏覽器視窗
                num_threads=1,
                last_crawled_time=last_crawled_time,
                ext_driver=ext_driver,  # 使用外部傳入的 driver（如果有的話）
                ext_cookies=ext_cookies,  # 使用外部傳入的 cookies（如果有的話）
                skip_url_collection=False,  # 需要收集 URL
                keywords=None,
                target_type="legislator",
                custom_urls_file=custom_urls_file,
                custom_urls_list=custom_urls_list,
                profile_username=profile_username,
                delay_min=delay_min,
                delay_max=delay_max,
                batch_rest=batch_rest,
                batch_size=batch_size,
                url_only=True  # 只收集 URL，不爬取內容
            )
            
            # 只返回 URL 收集結果，不爬取內容
            if isinstance(result, dict) and result.get('status') == 'success':
                url_count = result.get('url_count', 0)
                logger.info(f"✅ {legislator}: URL 收集成功，共 {url_count} 個 URL")
                return {
                    'legislator': legislator,
                    'status': 'success',
                    'url_count': url_count,
                    'post_count': 0,  # URL 收集階段不爬取內容
                    'has_account': has_account
                }
            else:
                error_msg = result.get('error', '未知錯誤') if isinstance(result, dict) else 'URL 收集失敗'
                logger.warning(f"⚠️ {legislator}: {error_msg}")
                return {
                    'legislator': legislator,
                    'status': 'failed',
                    'error': error_msg,
                    'has_account': has_account
                }
        
        elif no_login or content_only:
            # 使用不登入多執行緒模式
            # 不登入模式需要先有 URL 文件，所以需要先收集 URL
            # 這裡暫時假設 URL 已經收集好了（由之前的步驟完成）
            
            # 確定輸出目錄
            skip_url_collection = False  # 不登入模式需要先收集 URL
            if base_dir:
                current_dir = os.path.join(base_dir, "crawler")
            else:
                current_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                current_dir = os.path.join(current_dir, "crawler")
            
            data_dir = os.path.join(current_dir, 'data', 'threads', 'legislator')
            href_dir = os.path.join(current_dir, 'href', 'threads', 'legislator')
            os.makedirs(data_dir, exist_ok=True)
            
            # 讀取 URL 文件
            href_file_path = os.path.join(href_dir, f"{legislator}.json")
            if not os.path.exists(href_file_path):
                logger.warning(f"⚠️ {legislator}: 找不到 URL 文件 {href_file_path}，跳過")
                return {
                    'legislator': legislator,
                    'status': 'failed',
                    'error': '找不到 URL 文件',
                    'has_account': has_account
                }
            
            # 使用不登入多執行緒爬取
            logger.info(f"🚀 使用不登入多執行緒模式爬取 {legislator}（{num_threads} 個執行緒）")
            result = crawl_threads_without_login(
                legislator_names=[legislator],
                output_dir=data_dir,
                num_threads=num_threads,
                url_file_path=href_file_path
            )
            
            # 處理結果 - crawl_threads_without_login 返回格式為 {'status': 'success', 'total_urls': ..., 'success_count': ...}
            if isinstance(result, dict) and result.get('status') == 'success':
                # 從數據文件中讀取實際的貼文數量
                data_file_path = os.path.join(data_dir, f"{legislator}.json")
                post_count = 0
                try:
                    if os.path.exists(data_file_path):
                        with open(data_file_path, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            post_count = len(data) if isinstance(data, list) else 0
                except Exception as e:
                    logger.warning(f"⚠️ 讀取數據文件失敗: {e}")
                
                url_count = result.get('total_urls', 0)
                success_count = result.get('success_count', 0)
                logger.info(f"✅ {legislator}: 爬取成功，共 {post_count} 筆資料（URL: {url_count}, 成功: {success_count}）")
                return {
                    'legislator': legislator,
                    'status': 'success',
                    'url_count': url_count,
                    'post_count': post_count,
                    'has_account': has_account
                }
            else:
                error_msg = result.get('error', '未知錯誤') if isinstance(result, dict) else '爬取失敗'
                logger.warning(f"⚠️ {legislator}: {error_msg}")
                return {
                    'legislator': legislator,
                    'status': 'failed',
                    'error': error_msg,
                    'has_account': has_account
                }
        else:
            # 使用登入模式
            result = crawl_threads_all_in_one(
                name=legislator,
                output_dir=None,  # 使用預設目錄
                headless=False,  # 🔥 使用非 headless 模式，顯示瀏覽器視窗
                num_threads=1,
                last_crawled_time=last_crawled_time,
                ext_driver=None,
                ext_cookies=None,
                skip_url_collection=False,  # 需要收集URL
                keywords=None,
                target_type="legislator",
                custom_urls_file=custom_urls_file,
                custom_urls_list=custom_urls_list,
                profile_username=profile_username,
                delay_min=delay_min,
                delay_max=delay_max,
                batch_rest=batch_rest,
                batch_size=batch_size
            )
        
        if isinstance(result, dict) and result.get('status') == 'success':
            logger.info(f"✅ {legislator}: 爬取成功，共 {result.get('count', 0)} 筆資料")
            return {
                'legislator': legislator,
                'status': 'success',
                'url_count': result.get('url_count', 0),
                'post_count': result.get('count', 0),
                'has_account': has_account  # 標記是否有帳號
            }
        else:
            error_msg = result.get('error', '未知錯誤') if isinstance(result, dict) else '爬取失敗'
            logger.warning(f"⚠️ {legislator}: {error_msg}")
            return {
                'legislator': legislator,
                'status': 'failed',
                'error': error_msg,
                'has_account': has_account
            }
            
    except Exception as e:
        logger.error(f"❌ {legislator}: 爬取過程發生錯誤: {e}")
        import traceback
        traceback.print_exc()
        return {
            'legislator': legislator,
            'status': 'error',
            'error': str(e),
            'has_account': has_account
        }


def process_and_save_to_mongodb(
    legislators: List[str],
    base_dir: str,
    has_account_map: Dict[str, bool] = None
) -> bool:
    """
    處理爬取的資料並儲存到 MongoDB
    
    流程：
    1. 整合 crawler/data 的資料
    2. 轉換成 Gemini 格式
    3. 儲存到 MongoDB（包含 has_account 標記）
    4. 移入備份檔案
    
    參數:
        legislators: 立委列表
        base_dir: 專案根目錄
        has_account_map: 立委是否有帳號的映射 {"立委名稱": True/False}
    
    返回:
        是否成功
    """
    logger.info(f"\n{'='*60}")
    logger.info("📊 開始處理資料並儲存到 MongoDB")
    logger.info(f"{'='*60}")
    
    try:
        # 使用 IntelligentSocialMediaAnalyzer 的資料處理功能
        analyzer = IntelligentSocialMediaAnalyzer(base_dir)
        
        # 1. 資料整合階段
        logger.info("📊 第一階段：整合 crawler/data 資料...")
        if not analyzer.run_data_integration_stage(legislators, "legislator"):
            logger.error("❌ 資料整合失敗")
            return False
        
        # 2. MongoDB 智能更新階段（轉換成 Gemini 格式並插入）
        logger.info("💾 第二階段：轉換成 Gemini 格式並插入 MongoDB...")
        if not analyzer.run_mongodb_smart_update_stage(legislators, "legislator"):
            logger.error("❌ MongoDB 更新失敗")
            return False
        
        # 2.5. 更新立委的 has_account 標記到 MongoDB
        if has_account_map:
            logger.info("📝 更新立委的 has_account 標記到 MongoDB...")
            try:
                from pymongo import MongoClient
                client = MongoClient('mongodb://localhost:27017/')
                db = client['legislator_recall']
                legislators_collection = db['legislators']
                
                for legislator, has_account in has_account_map.items():
                    legislators_collection.update_one(
                        {'name': legislator},
                        {'$set': {'threads_has_account': has_account}},
                        upsert=False
                    )
                    logger.info(f"   - {legislator}: threads_has_account = {has_account}")
                
                client.close()
                logger.info("✅ has_account 標記更新完成")
            except Exception as e:
                logger.warning(f"⚠️ 更新 has_account 標記失敗: {e}，但不影響主要流程")
        
        # 3. 備份管理（移入備份檔案）
        logger.info("📦 第三階段：移入備份檔案...")
        if not analyzer.run_backup_management_auto():
            logger.warning("⚠️ 備份管理失敗，但繼續執行")
        
        logger.info("✅ 資料處理完成！")
        return True
        
    except Exception as e:
        logger.error(f"❌ 資料處理失敗: {e}")
        import traceback
        traceback.print_exc()
        return False


def main():
    """主函數"""
    parser = argparse.ArgumentParser(
        description='Threads 全立委爬蟲腳本（新邏輯版本）',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    
    parser.add_argument(
        '--config',
        type=str,
        default=None,
        help='自定義配置檔案路徑（JSON格式）'
    )
    
    parser.add_argument(
        '--days',
        type=int,
        default=400,
        help='爬取天數（預設：400天）'
    )
    
    parser.add_argument(
        '--legislators',
        nargs='+',
        default=None,
        help='指定要爬取的立委（省略則爬取所有立委）'
    )
    
    parser.add_argument(
        '--skip-crawl',
        action='store_true',
        help='跳過爬蟲階段，只執行資料處理（整合 → MongoDB → 備份）'
    )
    
    parser.add_argument(
        '--skip-process',
        action='store_true',
        help='跳過資料處理階段，只執行爬蟲'
    )
    
    parser.add_argument(
        '--url-only',
        action='store_true',
        help='只收集 URL，不爬取內容（第一階段）'
    )
    
    parser.add_argument(
        '--content-only',
        action='store_true',
        help='只爬取內容，不收集 URL（第二階段，需要先有 URL 文件）'
    )
    
    parser.add_argument(
        '--base-dir',
        type=str,
        default=None,
        help='專案根目錄路徑（預設：自動檢測）'
    )
    
    parser.add_argument(
        '--exclude',
        nargs='+',
        default=None,
        help='排除的立委名稱（例如：--exclude 丁學忠 傅崑萁）'
    )
    
    parser.add_argument(
        '--delay-min',
        type=float,
        default=15.0,
        help='每個 URL 之間的最小延遲時間（秒，預設：15秒）'
    )
    
    parser.add_argument(
        '--delay-max',
        type=float,
        default=25.0,
        help='每個 URL 之間的最大延遲時間（秒，預設：25秒）'
    )
    
    parser.add_argument(
        '--batch-rest',
        type=float,
        default=60.0,
        help='每處理 N 個 URL 後的額外休息時間（秒，預設：60秒）'
    )
    
    parser.add_argument(
        '--batch-size',
        type=int,
        default=5,
        help='每處理 N 個 URL 後休息一次（預設：5）'
    )
    
    parser.add_argument(
        '--no-login',
        action='store_true',
        help='使用不登入多執行緒模式（快速抓取，需要先有 URL 文件）'
    )
    
    parser.add_argument(
        '--login-only',
        action='store_true',
        help='只使用登入單執行緒模式（完整流程：收集 URL + 爬取內容，較慢但穩定）'
    )
    
    parser.add_argument(
        '--config-only',
        action='store_true',
        help='只爬取 config 中有配置的立委（有帳號的立委），跳過使用關鍵字搜尋的立委'
    )
    
    parser.add_argument(
        '--clear-threads-urls',
        action='store_true',
        help='強制清空 Threads URL 文件（備份後清空，用於重新抓取不同資料）'
    )
    
    parser.add_argument(
        '--num-threads',
        type=int,
        default=4,
        help='多執行緒模式下的執行緒數量（預設：4，僅在不登入模式下有效）'
    )
    
    args = parser.parse_args()
    
    # 確定專案根目錄
    if args.base_dir:
        base_dir = args.base_dir
    else:
        # 自動檢測：從腳本位置往上找到專案根目錄
        script_dir = os.path.dirname(os.path.abspath(__file__))
        base_dir = os.path.dirname(script_dir)  # backend/scripts -> backend -> project_root
    
    logger.info(f"📁 專案根目錄: {base_dir}")

    # 載入配置
    # 預設使用 threads_crawl_config.json（如果沒有指定其他配置）
    if args.config is None:
        # 取得配置檔案路徑（相對於腳本目錄）
        script_dir = os.path.dirname(os.path.abspath(__file__))
        default_config_path = os.path.join(script_dir, 'threads_crawl_config.json')
        if os.path.exists(default_config_path):
            args.config = default_config_path
            logger.info(f"📋 使用預設配置檔案: {default_config_path}")
        else:
            logger.warning(f"⚠️ 預設配置檔案不存在: {default_config_path}，將使用空配置")
    
    config = load_config(args.config)
    
    # 顯示載入的配置資訊
    if config:
        logger.info(f"📋 已載入 {len(config)} 位立委的配置")
        for leg_name, leg_config in list(config.items())[:5]:  # 只顯示前5個
            has_acc = leg_config.get('has_account', False)
            profile = leg_config.get('profile_username', '無')
            logger.info(f"   - {leg_name}: has_account={has_acc}, profile={profile}")
        if len(config) > 5:
            logger.info(f"   ... 還有 {len(config) - 5} 位立委的配置")

    # 獲取立委列表
    if args.legislators:
        legislators = args.legislators
        logger.info(f"📋 使用指定的立委列表: {len(legislators)} 位")
    else:
        legislators = get_all_legislators()
        if not legislators:
            logger.error("❌ 無法獲取立委列表，請檢查 MongoDB 連接")
            return 1
        logger.info(f"📋 使用所有立委列表: {len(legislators)} 位")
    
    # 🔥 如果使用 --config-only，只保留 config 中有配置的立委
    if args.config_only:
        original_count = len(legislators)
        legislators = [leg for leg in legislators if leg in config]
        filtered_count = original_count - len(legislators)
        logger.info(f"📋 --config-only 模式：只爬取 config 中有配置的立委")
        logger.info(f"   - 原始立委數: {original_count} 位")
        logger.info(f"   - 過濾後立委數: {len(legislators)} 位（config 中有配置）")
        logger.info(f"   - 跳過立委數: {filtered_count} 位（將使用關鍵字搜尋，不在此次爬取）")
        if legislators:
            logger.info(f"   - 將爬取的立委: {', '.join(legislators[:10])}{'...' if len(legislators) > 10 else ''}")
        else:
            logger.warning("⚠️ 沒有立委在 config 中有配置，無法執行爬取")
            return 1
    
    # 排除指定的立委
    if args.exclude:
        exclude_set = set(args.exclude)
        original_count = len(legislators)
        legislators = [l for l in legislators if l not in exclude_set]
        excluded = exclude_set & set(get_all_legislators())
        if excluded:
            logger.info(f"🚫 排除立委: {', '.join(excluded)}")
        logger.info(f"📋 排除後剩餘立委: {len(legislators)} 位（原本 {original_count} 位）")

    # 階段0: 備份現有資料（在爬取前執行）
    if not args.skip_crawl:
        logger.info(f"\n{'='*60}")
        logger.info("💾 階段0: 備份現有 data 和 href 資料")
        logger.info(f"{'='*60}")
        
        try:
            # 🔥 修正：BackupManager 需要專案根目錄或 backend 目錄
            # 如果 base_dir 是 backend 目錄，直接使用；否則嘗試找到 backend 目錄
            backup_base_dir = base_dir
            if os.path.basename(backup_base_dir) == "backend":
                # base_dir 已經是 backend 目錄，直接使用
                pass
            elif os.path.exists(os.path.join(backup_base_dir, "backend", "crawler")):
                # base_dir 是專案根目錄，使用 backend 子目錄
                backup_base_dir = os.path.join(backup_base_dir, "backend")
            elif os.path.exists(os.path.join(backup_base_dir, "crawler")):
                # base_dir 已經是 backend 目錄
                pass
            else:
                # 嘗試從當前腳本位置推斷
                script_dir = os.path.dirname(os.path.abspath(__file__))
                potential_backend = os.path.dirname(script_dir)  # backend/scripts -> backend
                if os.path.exists(os.path.join(potential_backend, "crawler")):
                    backup_base_dir = potential_backend
            
            logger.info(f"📁 備份使用目錄: {backup_base_dir}")
            
            # 確保目錄存在
            if not os.path.exists(os.path.join(backup_base_dir, "crawler")):
                logger.warning(f"⚠️ 找不到 crawler 目錄: {os.path.join(backup_base_dir, 'crawler')}")
                logger.warning("⚠️ 將跳過備份，繼續執行爬取")
            else:
                analyzer = IntelligentSocialMediaAnalyzer(backup_base_dir)
                if analyzer.run_backup_management_auto(force_clear_threads_urls=args.clear_threads_urls):
                    logger.info("✅ 備份完成，開始爬取")
                else:
                    logger.warning("⚠️ 備份失敗或沒有可備份的資料，但繼續執行爬取")
        except Exception as e:
            logger.warning(f"⚠️ 備份過程發生錯誤: {e}，但繼續執行爬取")
            import traceback
            traceback.print_exc()

    # 階段1: 爬取 Threads 資料
    if not args.skip_crawl:
        crawl_results = []
        
        # 🔥 判斷執行模式
        # 1. --login-only: 登入單執行緒完整流程（收集 URL + 爬取內容）
        # 2. --no-login: 不登入多執行緒快速抓取（需要先有 URL 文件）
        # 3. --url-only: 只收集 URL（登入模式）
        # 4. --content-only: 只爬取內容（可選擇登入或不登入）
        # 5. 預設：自動兩階段（登入收集 URL + 不登入快速爬取）
        
        use_login_only = args.login_only
        use_no_login = args.no_login and not args.content_only  # content_only 會單獨處理
        
        if use_login_only:
            # 模式1：登入單執行緒完整流程（收集 URL + 爬取內容）
            logger.info(f"\n{'='*60}")
            logger.info("🔐 模式1：登入單執行緒完整流程（收集 URL + 爬取內容）")
            logger.info(f"{'='*60}")
            logger.info("📋 特點：穩定可靠，但速度較慢")
            
            for i, legislator in enumerate(legislators, 1):
                logger.info(f"\n處理第 {i}/{len(legislators)} 位立委: {legislator}")
                
                result = crawl_threads_for_legislator(
                    legislator=legislator,
                    days=args.days,
                    config=config,
                    base_dir=base_dir,
                    no_login=False,  # 使用登入模式
                    num_threads=1,  # 單執行緒
                    delay_min=args.delay_min,
                    delay_max=args.delay_max,
                    batch_rest=args.batch_rest,
                    batch_size=args.batch_size
                )
                crawl_results.append(result)
                
                # 每爬取一個立委後稍作休息
                if i < len(legislators):
                    import time
                    time.sleep(5)
        
        elif use_no_login and not args.url_only and not args.content_only:
            # 模式2：不登入多執行緒快速抓取（需要先有 URL 文件）
            logger.info(f"\n{'='*60}")
            logger.info("🚀 模式2：不登入多執行緒快速抓取")
            logger.info(f"{'='*60}")
            logger.info(f"🔧 執行緒數: {args.num_threads}")
            logger.info("📋 特點：速度快，但需要先有 URL 文件")
            
            for i, legislator in enumerate(legislators, 1):
                logger.info(f"\n處理第 {i}/{len(legislators)} 位立委: {legislator}")
                
                result = crawl_threads_for_legislator(
                    legislator=legislator,
                    days=args.days,
                    config=config,
                    base_dir=base_dir,
                    no_login=True,  # 使用不登入模式
                    num_threads=args.num_threads,
                    delay_min=args.delay_min,
                    delay_max=args.delay_max,
                    batch_rest=args.batch_rest,
                    batch_size=args.batch_size,
                    content_only=True  # 只爬取內容，不收集 URL
                )
                crawl_results.append(result)
        
        elif not args.url_only and not args.content_only:
            # 預設：自動兩階段模式（登入收集 URL + 不登入快速爬取）
            # 自動兩階段模式：先收集 URL，再爬取內容
            logger.info(f"\n{'='*60}")
            logger.info("🚀 自動兩階段模式：先收集 URL，再快速爬取內容")
            logger.info(f"{'='*60}")
            
            # 階段1A: 收集所有立委的 URL（單執行緒登入，共用一個 driver）
            logger.info(f"\n{'='*60}")
            logger.info("🔍 階段1A: 收集所有立委的 URL（單執行緒登入模式，共用一個 driver）")
            logger.info(f"{'='*60}")
            
            # 初始化一個 driver，所有立委共用
            from crawler.thread_crawler import initialize_driver, login_to_threads
            shared_driver = None
            shared_cookies = None
            
            try:
                logger.info("🔐 初始化瀏覽器並登入 Threads（所有立委共用）...")
                shared_driver = initialize_driver(headless=False, thread_id=1)
                shared_cookies = login_to_threads(shared_driver, "a102358575@gmail.com", "A1B2C3D4E5F6G7H8I9")
                
                if not shared_cookies:
                    logger.error("❌ 登入失敗，無法繼續")
                    if shared_driver:
                        try:
                            shared_driver.quit()
                        except:
                            pass
                    return 1
                
                logger.info("✅ 登入成功，開始收集所有立委的 URL...")
                
                # 使用共用的 driver 收集所有立委的 URL
                for i, legislator in enumerate(legislators, 1):
                    logger.info(f"\n處理第 {i}/{len(legislators)} 位立委: {legislator}")
                    
                    result = crawl_threads_for_legislator(
                        legislator=legislator,
                        days=args.days,
                        config=config,
                        base_dir=base_dir,
                        url_only=True,  # 只收集 URL
                        ext_driver=shared_driver,  # 使用共用的 driver
                        ext_cookies=shared_cookies  # 使用共用的 cookies
                    )
                    crawl_results.append(result)
                    
                    # 每收集一個立委後稍作休息
                    if i < len(legislators):
                        import time
                        time.sleep(2)
                
                logger.info(f"\n{'='*60}")
                logger.info("✅ 階段1A 完成：所有立委的 URL 已收集完成")
                logger.info(f"{'='*60}")
                
            finally:
                # 關閉共用的 driver
                if shared_driver:
                    try:
                        logger.info("🔒 關閉共用的瀏覽器...")
                        shared_driver.quit()
                        logger.info("✅ 瀏覽器已關閉")
                    except Exception as e:
                        logger.warning(f"⚠️ 關閉瀏覽器時出錯: {e}")
            
            # 階段1B: 快速爬取內容（多執行緒不登入模式）
            logger.info(f"\n{'='*60}")
            logger.info("🚀 階段1B: 快速爬取內容（多執行緒不登入模式）")
            logger.info(f"{'='*60}")
            logger.info(f"🔧 執行緒數: {args.num_threads}")
            
            # 清空之前的結果，重新收集爬取結果
            crawl_results = []
            
            for i, legislator in enumerate(legislators, 1):
                logger.info(f"\n處理第 {i}/{len(legislators)} 位立委: {legislator}")
                
                result = crawl_threads_for_legislator(
                    legislator=legislator,
                    days=args.days,
                    config=config,
                    base_dir=base_dir,
                    no_login=True,  # 使用不登入模式
                    num_threads=args.num_threads,
                    delay_min=args.delay_min,
                    delay_max=args.delay_max,
                    batch_rest=args.batch_rest,
                    batch_size=args.batch_size,
                    content_only=True  # 只爬取內容
                )
                crawl_results.append(result)
        
        elif args.url_only:
            # 第一階段：只收集 URL（單執行緒登入模式）
            logger.info(f"\n{'='*60}")
            logger.info("🔍 階段1A: 收集所有立委的 URL（單執行緒登入模式）")
            logger.info(f"{'='*60}")
            logger.info("📋 模式：單執行緒登入 → 收集 URL → 關閉瀏覽器")
            
            for i, legislator in enumerate(legislators, 1):
                logger.info(f"\n處理第 {i}/{len(legislators)} 位立委: {legislator}")
                
                result = crawl_threads_for_legislator(
                    legislator=legislator,
                    days=args.days,
                    config=config,
                    base_dir=base_dir,
                    url_only=True  # 只收集 URL
                )
                crawl_results.append(result)
                
                # 每收集一個立委後稍作休息
                if i < len(legislators):
                    import time
                    time.sleep(3)
            
            logger.info(f"\n{'='*60}")
            logger.info("✅ URL 收集階段完成！")
            logger.info("💡 提示：現在可以執行第二階段（內容爬取）")
            logger.info("   命令：python crawl_threads_all_legislators.py --content-only --no-login --exclude 丁學忠 傅崑萁")
            logger.info(f"{'='*60}")
            
        elif args.content_only:
            # 第二階段：只爬取內容（多執行緒不登入模式）
            logger.info(f"\n{'='*60}")
            logger.info("🚀 階段1B: 爬取內容（多執行緒不登入模式）")
            logger.info(f"{'='*60}")
            logger.info(f"📋 模式：多執行緒不登入 → 快速爬取內容")
            logger.info(f"🔧 執行緒數: {args.num_threads}")
            
            for i, legislator in enumerate(legislators, 1):
                logger.info(f"\n處理第 {i}/{len(legislators)} 位立委: {legislator}")
                
                result = crawl_threads_for_legislator(
                    legislator=legislator,
                    days=args.days,
                    config=config,
                    base_dir=base_dir,
                    no_login=True,  # 使用不登入模式
                    num_threads=args.num_threads,
                    delay_min=args.delay_min,
                    delay_max=args.delay_max,
                    batch_rest=args.batch_rest,
                    batch_size=args.batch_size,
                    content_only=True  # 只爬取內容
                )
                crawl_results.append(result)
                
                # 多執行緒模式下不需要休息，因為已經有延遲控制
                # if i < len(legislators):
                #     import time
                #     time.sleep(2)
        
        else:
            # 預設模式：完整流程（登入模式，收集 URL + 爬取內容）
            logger.info(f"\n{'='*60}")
            logger.info("🕷️ 階段1: 爬取 Threads 資料（完整流程）")
            logger.info(f"{'='*60}")
            
            for i, legislator in enumerate(legislators, 1):
                logger.info(f"\n處理第 {i}/{len(legislators)} 位立委: {legislator}")
                
                result = crawl_threads_for_legislator(
                    legislator=legislator,
                    days=args.days,
                    config=config,
                    base_dir=base_dir,
                    no_login=args.no_login,
                    num_threads=args.num_threads,
                    delay_min=args.delay_min,
                    delay_max=args.delay_max,
                    batch_rest=args.batch_rest,
                    batch_size=args.batch_size
                )
                crawl_results.append(result)
                
                # 每爬取一個立委後稍作休息，避免過度負載
                if i < len(legislators):
                    import time
                    time.sleep(5)
        
        # 統計爬取結果
        success_count = sum(1 for r in crawl_results if r.get('status') == 'success')
        total_posts = sum(r.get('post_count', 0) for r in crawl_results)
        has_account_count = sum(1 for r in crawl_results if r.get('has_account', True))
        no_account_count = len(crawl_results) - has_account_count
        
        logger.info(f"\n{'='*60}")
        logger.info(f"📊 爬取階段完成統計:")
        logger.info(f"   - 成功: {success_count}/{len(legislators)} 位立委")
        logger.info(f"   - 總貼文數: {total_posts} 筆")
        logger.info(f"   - 有帳號: {has_account_count} 位（可計算 modularity）")
        logger.info(f"   - 無帳號: {no_account_count} 位（使用關鍵字搜尋，不計算 modularity）")
        logger.info(f"{'='*60}")
        
        # 列出沒有帳號的立委
        no_account_legislators = [
            r['legislator'] for r in crawl_results 
            if not r.get('has_account', True)
        ]
        if no_account_legislators:
            logger.info(f"⚠️ 沒有 Threads 帳號的立委（將不計算 modularity）:")
            for leg in no_account_legislators:
                logger.info(f"   - {leg}")
    else:
        logger.info("⏭️ 跳過爬蟲階段")
    
    # 階段2: 處理資料並儲存到 MongoDB
    if not args.skip_process:
        logger.info(f"\n{'='*60}")
        logger.info("📊 階段2: 處理資料並儲存到 MongoDB")
        logger.info(f"{'='*60}")
        
        # 只處理成功爬取的立委
        successful_legislators = [
            r['legislator'] for r in crawl_results 
            if r.get('status') == 'success'
        ] if not args.skip_crawl else legislators
        
        if successful_legislators:
            # 建立 has_account 映射
            has_account_map = {}
            if not args.skip_crawl:
                # 從爬取結果中提取 has_account 標記
                for r in crawl_results:
                    if r.get('status') == 'success':
                        has_account_map[r['legislator']] = r.get('has_account', True)
            else:
                # 如果跳過爬取階段，從配置中讀取
                for leg in successful_legislators:
                    leg_config = config.get(leg, {}) if config else {}
                    has_account = leg_config.get('has_account', True)
                    # 如果沒有配置任何帳號相關資訊，預設為沒有帳號
                    if not leg_config.get('profile_username') and not leg_config.get('custom_urls') and not leg_config.get('custom_urls_file'):
                        has_account = False
                    has_account_map[leg] = has_account
            
            if process_and_save_to_mongodb(successful_legislators, base_dir, has_account_map):
                logger.info("✅ 所有階段完成！")
            else:
                logger.error("❌ 資料處理階段失敗")
                return 1
        else:
            logger.warning("⚠️ 沒有成功爬取的立委，跳過資料處理階段")
    else:
        logger.info("⏭️ 跳過資料處理階段")
    
    logger.info("\n🎉 腳本執行完成！")
    return 0


if __name__ == '__main__':
    sys.exit(main())

