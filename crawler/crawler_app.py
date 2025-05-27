from dotenv import load_dotenv
load_dotenv()
import sys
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
from backend.config import get_mongo_config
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

    for name in names:
        print(f'========== 處理 {name} =========')
        try:
            print(f'--- PTT ---')
            crawl_ptt(name)
        except Exception as e:
            print(f'PTT 爬取失敗: {e}')
        try:
            print(f'--- YouTube ---')
            crawl_youtube_comments(name)
        except Exception as e:
            print(f'YouTube 爬取失敗: {e}')
        try:
            print(f'--- Facebook ---')
            #crawl_facebook(name)
        except Exception as e:
            print(f'Facebook 爬取失敗: {e}')
        try:
            print(f'--- Threads ---')
            crawl_threads_all_in_one(name, output_dir='./threads', headless=True, num_threads=4, ext_cookies=th_cookies)
        except Exception as e:
            print(f'Threads 爬取失敗: {e}')
        print(f'========== {name} 完成 =========\n')
    merge_all_data()

def import_to_mongo():
    legislators_col = db['legislators']
    crawler_col = db['Crawler_data']
    imported = 0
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
                    crawler_col.insert_one(item)
                    imported += 1
    return {'imported': imported}

if __name__ == '__main__':
    # 直接在命令列輸入多個人名
    if len(sys.argv) > 1:
        names = sys.argv[1:]
    else:
        # 或手動在這裡填入
        names = [  '徐巧芯' ,'賴士葆', '牛煦庭','萬美玲']
    main(names) #做到:threadss失敗 '廖偉翔',, 已完成'洪孟楷', '葉元之', '張智倫', '林德福', '羅明才', '廖先翔','王鴻薇',李彥秀 '羅智強''林沛祥', '涂權吉', '魯明哲', '呂玉玲','陳超明', '邱鎮軍', '顏寬恒', '楊瓊瓔','黃健豪', '羅廷瑋', '江啟臣', '馬文君', '游顥', '謝衣鳳', '丁學忠', '傅崐萁', '黃建賓',