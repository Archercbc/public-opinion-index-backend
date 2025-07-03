from dotenv import load_dotenv
load_dotenv()
import sys
import os
import json
import re
import shutil
import subprocess
import logging
import time
import traceback
import argparse
from datetime import datetime, timedelta
from collections import defaultdict, Counter
import jieba
import jieba.posseg as pseg
import numpy as np
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from webdriver_manager.chrome import ChromeDriverManager
from pymongo import MongoClient, UpdateOne, ASCENDING, DESCENDING
from pymongo.errors import BulkWriteError
from bson.objectid import ObjectId

# 設置相對導入
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
sys.path.append(parent_dir)

# 載入相關模組
from config import get_mongo_config
try:    
    from crawler.fb_crawler import crawl_facebook, crawl_facebook_with_urls, daily_crawler
    from crawler.thread_crawler import crawl_threads_all_in_one, get_logged_in_cookies as th_get_cookies, set_cookies_to_driver as th_set_cookies, login_to_threads
    from crawler.ptt_crawler import crawl_ptt
    from crawler.yt_crawler import crawl_youtube_comments
    from crawler.merge_all_data import main as merge_all_data
    from crawler.user_data_processor import consolidate_comments_from_files_by_user_parsed, save_consolidated_comments_by_user_parsed
except ImportError:
    # 如果在爬蟲目錄內運行
    from fb_crawler import crawl_facebook, crawl_facebook_with_urls, daily_crawler
    from thread_crawler import crawl_threads_all_in_one, get_logged_in_cookies as th_get_cookies, set_cookies_to_driver as th_set_cookies, login_to_threads
    from ptt_crawler import crawl_ptt
    from yt_crawler import crawl_youtube_comments
    from merge_all_data import main as merge_all_data
    from user_data_processor import consolidate_comments_from_files_by_user_parsed, save_consolidated_comments_by_user_parsed

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('crawler_app.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('crawler_app')

# 立委資料
LEGISLATORS = [
    "馬文君", "葉元之", "楊瓊瓔", "陳超明", "顏寬恒", "廖偉翔", "傅崐萁", "丁學忠", 
    "江啟臣", "邱鎮軍", "羅廷瑋", "黃健豪", "黃建賓", "謝衣鳳", "游顥", "牛煦庭", 
    "王鴻薇", "羅明才", "林思銘", "萬美玲", "呂玉玲", "廖先翔", "洪孟楷", "李彥秀", 
    "鄭正鈐", "徐巧芯", "羅智強", "徐欣瑩", "賴士葆", "林德福", "林沛祥", "涂權吉", 
    "張智倫", "邱若華", "魯明哲", "高虹安"
]

# 從 backend/config/recall_config.py 和 backend/src/recall_status.py 移出，不再定義在爬蟲中
# 使用 from config.recall_config import LEGISLATOR_ELECTORAL_COUNTS
# 使用 from src.recall_status import determine_recall_status, RECALL_STATUSES

# 初始化MongoDB連接
def init_mongodb():
    """初始化MongoDB連接"""
    try:
        # 從環境變數或設定檔取得連接資訊
        mongo_config = get_mongo_config()
        client = MongoClient(
            mongo_config['MONGODB_URI'],
            serverSelectionTimeoutMS=mongo_config['MONGODB_OPTIONS']['serverSelectionTimeoutMS'],
            connectTimeoutMS=mongo_config['MONGODB_OPTIONS']['connectTimeoutMS'],
            socketTimeoutMS=mongo_config['MONGODB_OPTIONS']['socketTimeoutMS'],
            maxPoolSize=mongo_config['MONGODB_OPTIONS']['maxPoolSize'],
            maxIdleTimeMS=mongo_config['MONGODB_OPTIONS']['maxIdleTimeMS'],
            waitQueueTimeoutMS=mongo_config['MONGODB_OPTIONS']['waitQueueTimeoutMS'],
            heartbeatFrequencyMS=mongo_config['MONGODB_OPTIONS']['heartbeatFrequencyMS'],
            retryWrites=mongo_config['MONGODB_OPTIONS']['retryWrites'],
            retryReads=mongo_config['MONGODB_OPTIONS']['retryReads'],
            w=mongo_config['MONGODB_OPTIONS']['w'],
            journal=mongo_config['MONGODB_OPTIONS']['journal'],
            appName=mongo_config['MONGODB_OPTIONS']['appName']
        )
        
        # 測試連接
        client.admin.command('ping')
        db = client[mongo_config['MONGODB_DBNAME']]
        logger.info(f"成功連接到 MongoDB: {mongo_config['MONGODB_URI']}")
        return client, db
    except Exception as e:
        logger.error(f"MongoDB 連接失敗: {e}")
        raise

# 爬蟲功能
def crawl_all_platforms(legislators, skip_ptt=False, skip_yt=False, skip_fb=False, skip_threads=False):
    """執行爬蟲任務，一次執行一種平台的爬蟲"""
    try:
        logger.info("開始執行爬蟲任務...")
        
        # 建立必要的目錄
        os.makedirs('fbdata', exist_ok=True)
        os.makedirs('alldata', exist_ok=True)
        os.makedirs(os.path.join(current_dir, 'cls_data'), exist_ok=True)
        os.makedirs(os.path.join(current_dir, 'cls_data', 'all_user_data_parsed2'), exist_ok=True)
        os.makedirs(os.path.join(current_dir, 'user_cls'), exist_ok=True)
        
        # 連接MongoDB獲取上次爬取時間
        db_client = init_mongodb()
        if not db_client:
            logger.error("無法連接MongoDB，將無法追蹤上次爬取時間")
            db = None
        else:
            db = db_client.get_database()
            legislators_col = db['legislators']
        
        # 1. 抓取 PTT 資料
        if not skip_ptt:
            logger.info("開始爬取 PTT 資料...")
            try:
                for legislator in legislators:
                    try:
                        # 獲取上次PTT爬取時間
                        last_crawled_time = None
                        if db:
                            legislator_doc = legislators_col.find_one({'name': legislator})
                            if legislator_doc and 'last_crawled_times' in legislator_doc:
                                last_crawled_time = legislator_doc['last_crawled_times'].get('ptt')
                        
                        logger.info(f"開始爬取 {legislator} 的 PTT 資料，上次爬取時間: {last_crawled_time}")
                        
                        # 帶入上次爬取時間，啟用headless模式
                        crawl_ptt(legislator, last_crawled_time=last_crawled_time, headless=True)
                        
                        # 更新爬取時間
                        if db:
                            legislators_col.update_one(
                                {'name': legislator},
                                {'$set': {'last_crawled_times.ptt': datetime.now()}},
                                upsert=True
                            )
                        
                        logger.info(f"{legislator} 的 PTT 資料爬取完成")
                    except Exception as e:
                        logger.error(f"爬取 {legislator} 的 PTT 資料時發生錯誤: {e}")
                        logger.error(traceback.format_exc())
                logger.info("PTT 資料爬取完成")
            except Exception as e:
                logger.error(f"爬取 PTT 資料時發生錯誤: {e}")
                logger.error(traceback.format_exc())
        else:
            logger.info("已跳過 PTT 資料爬取")
            
        # 在這裡合併 PTT 資料，這樣如果只要 PTT 資料，也能使用
        logger.info("開始合併 PTT 資料到 alldata 目錄...")
        try:
            merge_all_data(sources=['ptt'])
            logger.info("PTT 資料合併完成")
        except Exception as e:
            logger.error(f"合併 PTT 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())
        
        # 2. 抓取 YouTube 評論
        if not skip_yt:
            logger.info("開始爬取 YouTube 評論...")
            try:
                for legislator in legislators:
                    try:
                        # 獲取上次YouTube爬取時間
                        last_crawled_time = None
                        if db:
                            legislator_doc = legislators_col.find_one({'name': legislator})
                            if legislator_doc and 'last_crawled_times' in legislator_doc:
                                last_crawled_time = legislator_doc['last_crawled_times'].get('youtube')
                                
                        logger.info(f"開始爬取 {legislator} 的 YouTube 評論，上次爬取時間: {last_crawled_time}")
                        
                        # 帶入上次爬取時間，啟用headless模式
                        crawl_youtube_comments(legislator, last_crawled_time=last_crawled_time, headless=True)
                        
                        # 更新爬取時間
                        if db:
                            legislators_col.update_one(
                                {'name': legislator},
                                {'$set': {'last_crawled_times.youtube': datetime.now()}},
                                upsert=True
                            )
                            
                        logger.info(f"{legislator} 的 YouTube 評論爬取完成")
                    except Exception as e:
                        logger.error(f"爬取 {legislator} 的 YouTube 評論時發生錯誤: {e}")
                        logger.error(traceback.format_exc())
                logger.info("YouTube 評論爬取完成")
            except Exception as e:
                logger.error(f"爬取 YouTube 評論時發生錯誤: {e}")
                logger.error(traceback.format_exc())
        else:
            logger.info("已跳過 YouTube 評論爬取")
            
        # 合併 YouTube 資料
        logger.info("開始合併 YouTube 資料到 alldata 目錄...")
        try:
            merge_all_data(sources=['youtube'])
            logger.info("YouTube 資料合併完成")
        except Exception as e:
            logger.error(f"合併 YouTube 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())
        
        # 3. 抓取 Threads 評論
        if not skip_threads:
            logger.info("開始爬取 Threads 評論...")
            try:
                th_cookies = th_get_cookies()  # 獲取 Threads 的 cookies
                
                for legislator in legislators:
                    try:
                        # 獲取上次Threads爬取時間
                        last_crawled_time = None
                        if db:
                            legislator_doc = legislators_col.find_one({'name': legislator})
                            if legislator_doc and 'last_crawled_times' in legislator_doc:
                                last_crawled_time = legislator_doc['last_crawled_times'].get('threads')
                                
                        logger.info(f"開始爬取 {legislator} 的 Threads 評論，上次爬取時間: {last_crawled_time}")
                        
                        # 帶入上次爬取時間和cookies
                        crawl_threads_all_in_one(
                            legislator, 
                            output_dir='./threads', 
                            headless=True, 
                            num_threads=4, 
                            ext_cookies=th_cookies,
                            last_crawled_time=last_crawled_time
                        )
                        
                        # 更新爬取時間
                        if db:
                            legislators_col.update_one(
                                {'name': legislator},
                                {'$set': {'last_crawled_times.threads': datetime.now()}},
                                upsert=True
                            )
                            
                        logger.info(f"{legislator} 的 Threads 評論爬取完成")
                    except Exception as e:
                        logger.error(f"爬取 {legislator} 的 Threads 評論時發生錯誤: {e}")
                        logger.error(traceback.format_exc())
                logger.info("Threads 評論爬取完成")
            except Exception as e:
                logger.error(f"爬取 Threads 評論時發生錯誤: {e}")
                logger.error(traceback.format_exc())
        else:
            logger.info("已跳過 Threads 評論爬取")
            
        # 合併 Threads 資料
        logger.info("開始合併 Threads 資料到 alldata 目錄...")
        try:
            merge_all_data(sources=['threads'])
            logger.info("Threads 資料合併完成")
        except Exception as e:
            logger.error(f"合併 Threads 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())
        
        # 4. 抓取 Facebook 資料 (如果不跳過)
        if not skip_fb:
            logger.info("開始爬取 Facebook 資料...")
            try:
                # 每日爬蟲功能已經支援多位立委的連續爬取
                results = daily_crawler(legislators)
                
                # 更新爬取時間
                if db:
                    current_time = datetime.now()
                    for legislator in legislators:
                        legislators_col.update_one(
                            {'name': legislator},
                            {'$set': {'last_crawled_times.facebook': current_time}},
                            upsert=True
                        )
                        
                logger.info("Facebook 資料爬取完成")
            except Exception as e:
                logger.error(f"爬取 Facebook 資料時發生錯誤: {e}")
                logger.error(traceback.format_exc())
        else:
            logger.info("已跳過 Facebook 資料爬取")
            
        # 合併 Facebook 資料
        logger.info("開始合併 Facebook 資料到 alldata 目錄...")
        try:
            merge_all_data(sources=['facebook'])
            logger.info("Facebook 資料合併完成")
        except Exception as e:
            logger.error(f"合併 Facebook 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())
        
        # 最後，進行用戶資料統整與時間處理
        logger.info("開始進行用戶資料統整與時間處理...")
        try:
            consolidate_and_save_user_data()
            logger.info("用戶資料統整完成")
        except Exception as e:
            logger.error(f"用戶資料統整時發生錯誤: {e}")
            logger.error(traceback.format_exc())
            raise
        
        logger.info("爬蟲與資料處理任務已完成")
        return True
    except Exception as e:
        logger.error(f"執行爬蟲任務時發生錯誤: {e}")
        logger.error(traceback.format_exc())
        return False
def consolidate_and_save_user_data():
    """整合用戶資料並儲存"""
    try:
        # 用戶資料統整
        user_data = consolidate_comments_from_files_by_user_parsed()
        
        # 保存統整後的用戶資料
        save_consolidated_comments_by_user_parsed(user_data)
        
        logger.info("用戶資料統整與儲存完成")
        return True
    except Exception as e:
        logger.error(f"整合用戶資料時發生錯誤: {e}")
        logger.error(traceback.format_exc())
        return False

# 資料匯入MongoDB功能
def import_to_mongodb():
    """將整合後的資料匯入MongoDB"""
    try:
        logger.info("開始將資料匯入MongoDB...")
        client, db = init_mongodb()
        
        # 取得crawler_data集合
        crawler_col = db['crawler_data']
        
        # 確認資料集合存在
        if 'crawler_data' not in db.list_collection_names():
            logger.warning("crawler_data集合不存在，將自動建立")
        
        # 讀取alldata目錄下的所有json檔案
        alldata_dir = os.path.join(current_dir, 'alldata')
        if not os.path.exists(alldata_dir):
            logger.error(f"找不到alldata目錄: {alldata_dir}")
            return False
        
        # 計算總檔案數
        json_files = [f for f in os.listdir(alldata_dir) if f.endswith('.json')]
        total_files = len(json_files)
        logger.info(f"找到 {total_files} 個JSON檔案")
        
        # 計數器
        processed_files = 0
        total_documents = 0
        inserted_documents = 0
        
        # 批次插入設定
        batch_size = 5000
        
        for json_file in json_files:
            file_path = os.path.join(alldata_dir, json_file)
            legislator_name = os.path.splitext(json_file)[0]
            
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    documents = json.load(f)
                
                # 檢查是否為列表
                if not isinstance(documents, list):
                    logger.warning(f"{json_file} 不是一個列表，跳過")
                    continue
                
                # 處理每筆文件
                operations = []
                for doc in documents:
                    # 確保用戶欄位存在
                    if not doc.get('用戶'):
                        continue
                    
                    # 增加立委名稱欄位
                    doc['name'] = legislator_name
                    
                    # 將日期字串轉換為日期物件
                    if 'date' in doc and isinstance(doc['date'], str):
                        try:
                            doc['日期'] = doc['date']
                        except Exception:
                            pass
                    
                    # 用來查詢文件是否已存在
                    query = {
                        '用戶': doc['用戶'],
                        'name': doc['name']
                    }
                    
                    # 如果有留言內容，加入查詢條件
                    if 'content' in doc and doc['content']:
                        query['留言內容'] = doc['content']
                    elif '留言內容' in doc and doc['留言內容']:
                        query['留言內容'] = doc['留言內容']
                    
                    # 如果有標題，加入查詢條件
                    if 'title' in doc and doc['title']:
                        query['標題'] = doc['title']
                    elif '標題' in doc and doc['標題']:
                        query['標題'] = doc['標題']
                    
                    # 將英文欄位名稱轉換為中文
                    doc_to_insert = {}
                    field_mapping = {
                        'user': '用戶',
                        'content': '留言內容',
                        'title': '標題',
                        'date': '日期',
                        'source': 'source'
                    }
                    
                    for eng_field, zh_field in field_mapping.items():
                        if eng_field in doc and doc[eng_field]:
                            doc_to_insert[zh_field] = doc[eng_field]
                    
                    # 將未轉換的欄位保留
                    for key, value in doc.items():
                        if key not in field_mapping.values() and key not in field_mapping.keys():
                            doc_to_insert[key] = value
                    
                    # 構建更新操作
                    operations.append(
                        UpdateOne(
                            query,
                            {'$set': doc_to_insert},
                            upsert=True
                        )
                    )
                    
                    # 批次處理
                    if len(operations) >= batch_size:
                        try:
                            result = crawler_col.bulk_write(operations, ordered=False)
                            inserted_documents += result.upserted_count
                            total_documents += len(operations)
                            operations = []
                        except BulkWriteError as bwe:
                            logger.error(f"批量寫入錯誤: {bwe.details}")
                            total_documents += len(operations)
                            operations = []
                
                # 處理剩餘的操作
                if operations:
                    try:
                        result = crawler_col.bulk_write(operations, ordered=False)
                        inserted_documents += result.upserted_count
                        total_documents += len(operations)
                    except BulkWriteError as bwe:
                        logger.error(f"批量寫入錯誤: {bwe.details}")
                        total_documents += len(operations)
                
                processed_files += 1
                logger.info(f"處理進度: {processed_files}/{total_files} 檔案")
                
            except Exception as e:
                logger.error(f"處理 {json_file} 時發生錯誤: {e}")
                logger.error(traceback.format_exc())
        
        logger.info(f"資料匯入完成！總共處理 {total_documents} 筆資料，成功插入 {inserted_documents} 筆")
        
        # 建立索引
        logger.info("建立索引以優化查詢效能...")
        crawler_col.create_index([('用戶', ASCENDING)])
        crawler_col.create_index([('name', ASCENDING)])
        crawler_col.create_index([('日期', DESCENDING)])
        crawler_col.create_index([('source', ASCENDING)])
        crawler_col.create_index([('情感標籤', ASCENDING)])
        crawler_col.create_index([('情緒', ASCENDING)])
        
        logger.info("索引建立完成")
        return True
    except Exception as e:
        logger.error(f"匯入MongoDB時發生錯誤: {e}")
        logger.error(traceback.format_exc())
        return False

def parse_arguments():
    """解析命令行參數"""
    parser = argparse.ArgumentParser(description='Facebook 爬蟲與資料處理工具')
    parser.add_argument('--skip-crawling', action='store_true', help='跳過爬蟲階段，直接進行資料處理')
    parser.add_argument('--skip-fb', action='store_true', help='跳過 Facebook 爬蟲')
    parser.add_argument('--skip-import', action='store_true', help='跳過 MongoDB 匯入')
    parser.add_argument('--verbose', action='store_true', help='顯示詳細日誌')
    parser.add_argument('--fb', action='store_true', help='只抓取 Facebook 資料（預設就只抓 Facebook）')
    parser.add_argument('--yt', action='store_true', help='只抓取 YouTube 資料')
    parser.add_argument('--threads', action='store_true', help='只抓取 Threads 資料')
    parser.add_argument('--yt-threads', action='store_true', help='只抓取 YouTube 和 Threads 資料')
    parser.add_argument('--legislator', type=str, help='指定要爬取的立委名稱')
    return parser.parse_args()

def main():
    """主函數"""
    args = parse_arguments()
    
    # 設置平台爬蟲參數 (預設值)
    skip_ptt = True    # 預設不跳過 PTT
    skip_yt = False     # 預設不跳過 YouTube
    skip_fb = True     # 預設跳過 Facebook
    skip_threads = False # 預設不跳過 Threads
    
    # 只抓取高虹安的資料
    target_legislators = ["高虹安"]
    
    # 根據命令列參數設置爬蟲選項
    if args.fb:
        # 只抓取 Facebook
        skip_ptt = True
        skip_yt = True
        skip_fb = False
        skip_threads = True
        logger.info("已設定只抓取 Facebook 資料")
    elif args.yt:
        # 只抓取 YouTube
        skip_ptt = True
        skip_yt = False
        skip_fb = True
        skip_threads = True
        logger.info("已設定只抓取 YouTube 資料")
    elif args.threads:
        # 只抓取 Threads
        skip_ptt = True
        skip_yt = True
        skip_fb = True
        skip_threads = False
        logger.info("已設定只抓取 Threads 資料")
    elif args.yt_threads:
        # 只抓取 YouTube 和 Threads
        skip_ptt = True
        skip_yt = False
        skip_fb = True
        skip_threads = False
        logger.info("已設定只抓取 YouTube 和 Threads 資料")
    
    # 如果指定了立委名稱，使用指定的立委
    if args.legislator:
        target_legislators = [args.legislator]
        logger.info(f"已設定只抓取 {args.legislator} 的資料")
    else:
        logger.info("已設定只抓取高虹安的資料")
    
    # 執行爬蟲
    if not args.skip_crawling:
        crawl_all_platforms(
            target_legislators,
            skip_ptt=skip_ptt,
            skip_yt=skip_yt,            skip_fb=skip_fb,
            skip_threads=skip_threads
        )
    # 根據參數設置日誌級別
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    
    try:
        logger.info("開始執行社群媒體資料處理流程...")
        
        # 1. 執行爬蟲任務與資料處理 (爬蟲 -> 合併到 alldata -> 處理時間與用戶統整 -> 儲存到 cls_data/all_user_data_parsed2)
        if not args.skip_crawling:
            logger.info("開始執行爬蟲與資料處理任務...")
            crawl_all_platforms(
                target_legislators,
                skip_ptt=skip_ptt,
                skip_yt=skip_yt,
                skip_fb=skip_fb,
                skip_threads=skip_threads
            )
        else:
            logger.info("已跳過爬蟲與資料處理階段")
        
        # 2. MongoDB匯入階段
        if not args.skip_import:
            logger.info("開始匯入資料到MongoDB...")
            import_to_mongodb()
        else:
            logger.info("已跳過MongoDB匯入階段")
        
        logger.info("所有處理流程已完成")
        
    except Exception as e:
        logger.error(f"執行過程中發生錯誤: {e}")
        logger.error(traceback.format_exc())
        return 1
    
    return 0

if __name__ == "__main__":
    sys.exit(main())
