from dotenv import load_dotenv
load_dotenv()
import sys
from datetime import datetime, timedelta
from crawler.fb_crawler import crawl_facebook
from crawler.thread_crawler import crawl_threads_all_in_one, get_logged_in_cookies as th_get_cookies, set_cookies_to_driver as th_set_cookies, login_to_threads
from crawler.ptt_crawler import crawl_ptt
from crawler.yt_crawler import crawl_youtube_comments
from crawler.merge_all_data import main as merge_all_data
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from webdriver_manager.chrome import ChromeDriverManager
import json
from pymongo import MongoClient
from config import get_mongo_config
import os

mongo_conf = get_mongo_config()
client = MongoClient(mongo_conf['MONGODB_URI'])
db = client[mongo_conf['MONGODB_DBNAME']]

ALDATA_DIR = os.path.join(os.path.dirname(__file__), 'alldata')

def get_threads_cookies():
    th_options = Options()
    th_options.add_argument('--headless')
    th_options.add_argument('--mute-audio')
    th_options.add_argument('--window-size=1920,1080')
    th_options.add_argument('--ignore-certificate-errors')  # 新增
    th_options.add_argument('--ignore-ssl-errors')          # 新增
    th_driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=th_options)
    login_to_threads(th_driver, os.environ.get('THREADS_EMAIL'), os.environ.get('THREADS_PASSWORD'))
    th_cookies = th_get_cookies(th_driver)
    th_driver.quit()
    return th_cookies

def main(names):
    th_cookies = get_threads_cookies()
    
    # 連接到 MongoDB 以獲取上次爬取時間
    legislators_col = db['legislators']
    
    for name in names:
        print(f'========== 處理 {name} =========')
        
        # 獲取此立委的上次爬取時間記錄
        legislator = legislators_col.find_one({'name': name})
        last_crawled_times = {}
        
        if legislator and 'last_crawled_times' in legislator:
            last_crawled_times = legislator['last_crawled_times']
        
        # 定義一個月前的時間點，用於判斷是否需要重新抓取
        one_month_ago = datetime.now() - timedelta(days=30)
        
        try:
            print(f'--- PTT ---')
            ptt_last_time = last_crawled_times.get('ptt')
            ptt_url_file, ptt_data_file = crawl_ptt(name, num_threads=8, last_crawled_time=ptt_last_time)
            
            # 更新上次爬取時間
            if ptt_data_file:
                legislators_col.update_one(
                    {'name': name},
                    {'$set': {'last_crawled_times.ptt': datetime.now()}},
                    upsert=True
                )
                print(f"更新 {name} 的 PTT 爬取時間為 {datetime.now()}")
        except Exception as e:
            print(f'PTT 爬取失敗: {e}')
        
        try:
            print(f'--- YouTube ---')
            yt_last_time = last_crawled_times.get('youtube')
            yt_data_file = crawl_youtube_comments(name, last_crawled_time=yt_last_time)
            
            # 更新上次爬取時間
            if yt_data_file:
                legislators_col.update_one(
                    {'name': name},
                    {'$set': {'last_crawled_times.youtube': datetime.now()}},
                    upsert=True
                )
                print(f"更新 {name} 的 YouTube 爬取時間為 {datetime.now()}")
        except Exception as e:
            print(f'YouTube 爬取失敗: {e}')
        
        try:
            print(f'--- Facebook ---')
            #fb_last_time = last_crawled_times.get('facebook')
            #crawl_facebook(name, last_crawled_time=fb_last_time)
            
            # 如果 Facebook 爬蟲成功，更新時間
            #legislators_col.update_one(
            #    {'name': name},
            #    {'$set': {'last_crawled_times.facebook': datetime.now()}},
            #    upsert=True
            #)
        except Exception as e:
            print(f'Facebook 爬取失敗: {e}')
        
        try:
            print(f'--- Threads ---')
            threads_last_time = last_crawled_times.get('threads')
            threads_data_file = crawl_threads_all_in_one(
                name, 
                output_dir='./threads', 
                headless=True, 
                num_threads=4, 
                ext_cookies=th_cookies,
                last_crawled_time=threads_last_time
            )
            
            # 更新上次爬取時間
            if threads_data_file:
                legislators_col.update_one(
                    {'name': name},
                    {'$set': {'last_crawled_times.threads': datetime.now()}},
                    upsert=True
                )
                print(f"更新 {name} 的 Threads 爬取時間為 {datetime.now()}")
        except Exception as e:
            print(f'Threads 爬取失敗: {e}')
        
        print(f'========== {name} 完成 =========\n')
    
    merge_all_data()

# 修改 import_to_mongo 函數以避免重複數據
def import_to_mongo():
    legislators_col = db['legislators']
    crawler_col = db['Crawler_data']
    imported = 0
    updated = 0
    
    for filename in os.listdir(ALDATA_DIR):
        if filename.endswith('.json'):
            name = filename.replace('.json', '')
            legislator = legislators_col.find_one({'name': name})
            legislator_id = legislator['id'] if legislator else None
            
            with open(os.path.join(ALDATA_DIR, filename), 'r', encoding='utf-8') as f:
                try:
                    data = json.load(f)
                except Exception:
                    continue
                
                if isinstance(data, dict):
                    data = [data]
                
                for item in data:
                    item['legislator_id'] = legislator_id
                    item['name'] = name
                    
                    # 構建查詢條件 - 根據平台特定ID進行查詢
                    query = {'name': name}
                    
                    # 根據不同平台選擇不同的唯一ID字段
                    if 'ptt_post_id' in item and item['ptt_post_id']:
                        query['ptt_post_id'] = item['ptt_post_id']
                    elif 'youtube_comment_id' in item and item['youtube_comment_id']:
                        query['youtube_comment_id'] = item['youtube_comment_id']
                    elif 'threads_post_id' in item and item['threads_post_id']:
                        query['threads_post_id'] = item['threads_post_id']
                    else:
                        # 如果沒有唯一ID，則使用複合鍵
                        if '標題' in item: query['標題'] = item['標題']
                        if '留言內容' in item: query['留言內容'] = item['留言內容']
                        if '日期' in item: query['日期'] = item['日期']
                        if '用戶' in item: query['用戶'] = item['用戶']
                        if 'source' in item: query['source'] = item['source']
                    
                    # 使用 update_one 配合 upsert=True 來避免重複
                    result = crawler_col.update_one(
                        query,
                        {'$set': item},
                        upsert=True
                    )
                    
                    if result.matched_count > 0:
                        updated += 1
                    else:
                        imported += 1
    
    return {'imported': imported, 'updated': updated}

if __name__ == '__main__':
    # 直接在命令列輸入多個人名
    if len(sys.argv) > 1:
        names = sys.argv[1:]
    else:
        # 從 MongoDB 的 legislators 集合獲取所有立委姓名
        legislators_col = db['legislators']
        legislators_cursor = legislators_col.find({}, {'name': 1})
        names = [legislator['name'] for legislator in legislators_cursor if 'name' in legislator]
        
        if not names:
            print('警告：未從數據庫找到任何立委名稱，請確保 legislators 集合中有數據')
            sys.exit(1)
        
        print(f'從數據庫獲取到 {len(names)} 位立委姓名：{", ".join(names)}')
    
    main(names)