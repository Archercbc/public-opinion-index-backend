from dotenv import load_dotenv
load_dotenv()
import os
import csv
import json
import time
import random
import threading
import queue
from datetime import datetime, timedelta
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, SessionNotCreatedException
from webdriver_manager.chrome import ChromeDriverManager
from bs4 import BeautifulSoup
import re

THREADS_EMAIL = os.environ.get('THREADS_EMAIL')
THREADS_PASSWORD = os.environ.get('THREADS_PASSWORD')

def initialize_driver(headless=True):
    options = Options()
    
    options.add_argument('--mute-audio')
    options.add_argument('--headless') # 確保無頭模式被正確設置
    options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-infobars")
    options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--log-level=3")
    try:
        service = Service(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=service, options=options)
        return driver
    except SessionNotCreatedException as e:
        print(f"創建 WebDriver 會話失敗: {e}")
        return None

def login_to_threads(driver, username, password):
    driver.set_window_size(1920, 1080)
    login_url = "https://www.threads.net/login/?hl=zh-tw"
    driver.get(login_url)
    try:
        username_input = WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "input[autocomplete='username']"))
        )
        password_input = WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='password']"))
        )
        username_input.send_keys(username)
        password_input.send_keys(password)
        password_input.send_keys(Keys.RETURN)

        print("登入成功或登入過程已開始。")
        time.sleep(15)
    except Exception as e:
        print(f"登入過程中出現問題: {e}")

def search_in_threads(driver, input_name):
    time.sleep(5)
    driver.get("https://www.threads.net/search")
    time.sleep(2)
    try:
        search_box = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, 'input[type="search"]'))
        )
        search_box.clear()
        search_box.send_keys(input_name)
        search_box.send_keys(Keys.RETURN)
    except Exception:
        print(f"未找到輸入框或元素不可互動")

def scrape_post_urls(driver, max_scroll_attempts=10):
    post_urls = []
    counter = 0
    last_height = driver.execute_script("return document.body.scrollHeight")
    while counter <= max_scroll_attempts:
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(3)
        try:
            post_elements = driver.find_elements(By.CSS_SELECTOR, "a.x1i10hfl.xjbqb8w.x1ejq31n.xd10rxx.x1sy0etr.x17r0tee.x972fbf.xcfux6l.x1qhh985.xm0m39n.x9f619.x1ypdohk.xt0psk2.xe8uvvx.xdj266r.x11i5rnm.xat24cr.x1mh8g0r.xexx8yu.x4uap5.x18d9i69.xkhd6sd.x16tdsg8.x1hl2dhg.xggy1nq.x1a2a7pz.x1lku1pv.x12rw4y6.xrkepyr.x1citr7e.x37wo2f")
            for post in post_elements:
                url = post.get_attribute('href')
                if url and url not in post_urls:
                    post_urls.append(url)
        except Exception:
            continue
        counter += 1
        time.sleep(2)
        new_height = driver.execute_script("return document.body.scrollHeight")
        if new_height == last_height:
            break
        last_height = new_height
    driver.execute_script("window.scrollTo(0, 0)")
    time.sleep(2)
    return post_urls

def fetch_users(driver):
    unique_users = []
    user_elements = driver.find_elements(By.CSS_SELECTOR, '.x6s0dn4.x78zum5.x1q0g3np')
    for user_element in user_elements:
        text = user_element.text.replace('\n', '').strip()
        unique_users.append(text)
    unique_users = [user for user in unique_users if user]
    return unique_users

def fetch_comments(driver):
    detailed_soup = BeautifulSoup(driver.page_source, 'html.parser')
    time.sleep(2)
    driver.execute_script("window.scrollTo(0, 0);")
    spans = detailed_soup.select('span.x1lliihq.x1plvlek.xryxfnj.x1n2onr6.x193iq5w.xeuugli.x1fj9vlw.x13faqbe.x1vvkbs.x1s928wv.xhkezso.x1gmr53x.x1cpjm7i.x1fgarty.x1943h6x.x1i0vuye.xjohtrz.xo1l8bm.xp07o12.x1yc453h.xat24cr.xdj266r')
    unique_article = [span.text.strip() for span in spans]
    return unique_article

def fetch_likes(driver):
    soupss = BeautifulSoup(driver.page_source, 'lxml')
    all_pages = soupss.select('body._ammd._aqff.system-fonts--body.segoe')
    all_pages_combined = ' '.join([page.text for page in all_pages])
    likes = re.findall(r'讚(\d+)', all_pages_combined)
    if likes:
        likes = likes[1:]
    return [int(like) for like in likes]

def fetch_times(driver):
    detailed_soup = BeautifulSoup(driver.page_source, 'html.parser')
    time_elements = detailed_soup.select('span.html-span.xdj266r.x11i5rnm.xat24cr.x1mh8g0r.xexx8yu.x4uap5.x18d9i69.xkhd6sd.x1hl2dhg.x16tdsg8.x1vvkbs')
    unique_times = [time_element.text.strip() for time_element in time_elements]
    return unique_times

def clean_comments1(comments):
    return [comment.replace('\xa0', ' ').replace('\n', ' ').replace('翻譯', '') for comment in comments]

# --- 新增的時間轉換函式 ---
def convert_relative_time_to_datetime(relative_time_str, current_scrape_time):
    """
    將相對時間字串（例如「3小時」、「17分鐘」、「1天」）
    轉換為基於抓取時間的實際 datetime 物件。
    """
    relative_time_str = relative_time_str.strip()

    if "秒" in relative_time_str:
        value = int(re.search(r'(\d+)', relative_time_str).group(1))
        return current_scrape_time - timedelta(seconds=value)
    elif "分鐘" in relative_time_str:
        value = int(re.search(r'(\d+)', relative_time_str).group(1))
        return current_scrape_time - timedelta(minutes=value)
    elif "小時" in relative_time_str:
        value = int(re.search(r'(\d+)', relative_time_str).group(1))
        return current_scrape_time - timedelta(hours=value)
    elif "天" in relative_time_str:
        value = int(re.search(r'(\d+)', relative_time_str).group(1))
        return current_scrape_time - timedelta(days=value)
    elif "週" in relative_time_str:
        value = int(re.search(r'(\d+)', relative_time_str).group(1))
        return current_scrape_time - timedelta(weeks=value)
    elif "月" in relative_time_str: # 處理「X個月」或「X月」
        value = int(re.search(r'(\d+)', relative_time_str).group(1))
        return current_scrape_time - timedelta(days=value * 30) # 簡化為30天
    elif "年" in relative_time_str:
        value = int(re.search(r'(\d+)', relative_time_str).group(1))
        return current_scrape_time - timedelta(days=value * 365) # 簡化為365天
    else:
        # 如果是明確的日期格式，例如 "5月26日" 或 "2025年5月26日"
        # 這裡可以根據需要擴展，但通常Threads的舊貼文會顯示完整日期
        try:
            # 嘗試解析可能是 "MM月DD日" 的格式
            if "月" in relative_time_str and "日" in relative_time_str and "年" not in relative_time_str:
                month, day = map(int, re.findall(r'(\d+)[月日]', relative_time_str))
                # 假設是今年
                return datetime(current_scrape_time.year, month, day, 0, 0, 0)
            # 嘗試解析可能是 "YYYY年MM月DD日" 的格式
            elif "年" in relative_time_str and "月" in relative_time_str and "日" in relative_time_str:
                year, month, day = map(int, re.findall(r'(\d+)[年月]', relative_time_str))
                return datetime(year, month, day, 0, 0, 0)
        except ValueError:
            pass # 解析失敗則返回原始字串
        return relative_time_str # 無法轉換則返回原始字串
# --- 時間轉換函式結束 ---

def save_to_json(user_list, time_list, content_list, reply_users, reply_comments, reply_likes, reply_times, file_name):
    main_post = {
        "用戶": user_list[0] if user_list else '',
        "時間": time_list[0] if time_list else '',
        "內容": content_list[0] if content_list else ''
    }
    replies = []
    for i in range(len(reply_comments)):
        reply = {
            "用戶": reply_users[i] if i < len(reply_users) else '',
            "留言": reply_comments[i],
            "按讚數": reply_likes[i] if i < len(reply_likes) else 0,
            "時間": reply_times[i] if i < len(reply_times) else ''
        }
        replies.append(reply)
    data = {
        "主貼文": main_post,
        "回覆": replies
    }
    if os.path.isfile(file_name):
        with open(file_name, "r", encoding="utf-8") as file:
            existing_data = json.load(file)
        existing_data.append(data)
    else:
        existing_data = [data]
    with open(file_name, "w", encoding="utf-8") as file:
        json.dump(existing_data, file, ensure_ascii=False, indent=4)
    print(f"已保存至 {file_name}")

def get_logged_in_cookies(driver):
    return driver.get_cookies()

def set_cookies_to_driver(driver, cookies):
    try:
        driver.get("https://www.threads.net")
    except Exception:
        pass
    for cookie in cookies:
        try:
            driver.add_cookie(cookie)
        except Exception:
            pass
    try:
        driver.refresh()
        time.sleep(2)
    except Exception:
        pass
        
def extract_post_id_from_url(url):
    """
    從 Threads 的 URL 中提取貼文 ID
    
    參數:
        url: Threads 貼文的完整 URL
    
    返回:
        貼文 ID 字串或 None
    """
    # Threads URL 格式通常是 https://www.threads.net/@username/post/ID
    match = re.search(r'/post/([^/?]+)', url)
    if match:
        return match.group(1)
    return None

def crawl_single_url(driver, url, cookies):
    driver.set_page_load_timeout(30)
    set_cookies_to_driver(driver, cookies)
    retry_count = 0
    max_retries = 3
    while retry_count < max_retries:
        try:
            driver.get(url)
            WebDriverWait(driver, 100).until(EC.presence_of_element_located((By.CSS_SELECTOR, '.x6s0dn4.x78zum5.x1q0g3np')))
            time.sleep(random.uniform(2, 4))

            # 在這裡獲取爬取當下時間作為基準
            current_scrape_time = datetime.now()
            
            # 提取貼文 ID
            post_id = extract_post_id_from_url(url)

            unique_users = fetch_users(driver)
            unique_article = fetch_comments(driver)
            likes = fetch_likes(driver)
            unique_times = fetch_times(driver)

            final_likes = [likes[i] if i < len(likes) else 0 for i in range(len(unique_article))]
            user_comments = clean_comments1(unique_article)

            # 為確保用戶列表與評論匹配，如果用戶列表不足，補齊空字串
            for i in range(len(user_comments)):
                if i >= len(unique_users):
                    unique_users.append('')

            # --- 時間轉換應用於抓取到的數據 ---
            converted_main_post_time = convert_relative_time_to_datetime(unique_times[0] if unique_times else '', current_scrape_time)
            main_post_formatted_time = converted_main_post_time.strftime("%Y-%m-%d") if isinstance(converted_main_post_time, datetime) else converted_main_post_time

            converted_reply_times = []
            for i in range(1, len(unique_times)): # 從第二個時間（回覆時間）開始
                converted_time = convert_relative_time_to_datetime(unique_times[i], current_scrape_time)
                formatted_time = converted_time.strftime("%Y-%m-%d") if isinstance(converted_time, datetime) else converted_time
                converted_reply_times.append(formatted_time)
            # --- 時間轉換結束 ---
            
            # 為每個回覆生成唯一 ID
            replies_with_ids = []
            for i in range(len(user_comments) - 1):
                reply_id = None
                if post_id and unique_users[i+1] and i < len(converted_reply_times):
                    # 創建唯一 ID：貼文ID-用戶名-時間戳
                    reply_id = f"{post_id}-{unique_users[i+1]}-{converted_reply_times[i]}"
                
                replies_with_ids.append({
                    "threads_comment_id": reply_id,
                    "用戶": unique_users[i+1] if i + 1 < len(unique_users) else '',
                    "留言": user_comments[i+1],
                    "按讚數": final_likes[i+1] if i + 1 < len(final_likes) else 0,
                    "時間": converted_reply_times[i] if i < len(converted_reply_times) else ''
                })

            post_data = {
                "source": "threads",
                "threads_post_id": post_id,
                "threads_post_url": url,
                "主貼文": {
                    "用戶": unique_users[0] if unique_users else '',
                    "時間": main_post_formatted_time,
                    "內容": user_comments[0] if user_comments else ''
                },
                "回覆": replies_with_ids
            }
            is_main_post_empty = not any(post_data["主貼文"].values())
            is_replies_empty = not post_data["回覆"]
            if not is_main_post_empty and not is_replies_empty:
                return post_data, None
            break
        except TimeoutException as te:
            retry_count += 1
            driver.quit()
            driver = initialize_driver(True)
            if driver is not None:
                driver.set_page_load_timeout(30)
                set_cookies_to_driver(driver, cookies)
            time.sleep(5)
        except Exception as e:
            break
    return None, f"重試{max_retries}次失敗"

def fetch_url_with_timeout(target, args=(), timeout=180):
    result = {}
    def wrapper():
        try:
            value, error = target(*args)
            result['value'] = value
            result['error'] = error
        except Exception as e:
            result['value'] = None
            result['error'] = e
    t = threading.Thread(target=wrapper)
    t.start()
    t.join(timeout)
    if t.is_alive():
        return None, 'timeout'
    return result.get('value'), result.get('error')

def crawl_worker(url_queue, cookies, headless, result_list, lock, failed_log_path=None, name=None, last_crawled_time=None):
    while True:
        url = url_queue.get()
        if url is None:
            url_queue.task_done()
            break
        driver = initialize_driver(headless)
        if driver is None:
            url_queue.task_done()
            continue
        try:
            post_data, error = fetch_url_with_timeout(
                crawl_single_url, args=(driver, url, cookies), timeout=180
            )
            if post_data:
                # 檢查貼文日期是否晚於上次爬取時間
                should_add = True
                if last_crawled_time:
                    main_post_time_str = post_data["主貼文"]["時間"]
                    try:
                        main_post_time = datetime.strptime(main_post_time_str, "%Y-%m-%d")
                        if main_post_time <= last_crawled_time:
                            print(f"跳過舊貼文: {url}, 日期為 {main_post_time_str}")
                            should_add = False
                    except (ValueError, TypeError):
                        # 如果日期格式無法解析，仍然保留貼文
                        pass
                
                if should_add:
                    with lock:
                        # 檢查這個貼文 ID 是否已經存在於結果列表中
                        post_id = post_data.get("threads_post_id")
                        existing_post = next((p for p in result_list if p.get("threads_post_id") == post_id), None)
                        
                        if existing_post:
                            # 更新現有貼文
                            existing_post.update(post_data)
                            print(f"更新貼文: {url}")
                        else:
                            # 添加新貼文
                            result_list.append(post_data)
                            print(f"添加新貼文: {url}")
            else:
                print(f"Thread {threading.get_ident()}: {url} 失敗，原因: {error}")
                if failed_log_path is not None:
                    with lock:
                        if os.path.exists(failed_log_path):
                            with open(failed_log_path, 'r', encoding='utf-8') as f:
                                try:
                                    failed_data = json.load(f)
                                except Exception:
                                    failed_data = {}
                        else:
                            failed_data = {}
                        if name not in failed_data:
                            failed_data[name] = []
                        failed_data[name].append(url)
                        with open(failed_log_path, 'w', encoding='utf-8') as f:
                            json.dump(failed_data, f, ensure_ascii=False, indent=2)
        finally:
            driver.quit()
            url_queue.task_done()

def multi_thread_crawl_posts(post_urls, cookies, output_path, headless=True, num_threads=1, name=None, 
                       last_crawled_time=None, processed_post_ids=None):
    """
    多執行緒爬取貼文，支援增量式更新
    
    參數:
        post_urls: 要爬取的貼文URL列表
        cookies: 登入cookies
        output_path: 輸出路徑
        headless: 是否使用無界面模式
        num_threads: 執行緒數量
        name: 搜尋關鍵字
        last_crawled_time: 上次爬取的時間點
        processed_post_ids: 已處理過的貼文ID集合
    """
    # 載入已有的資料（如果存在）
    results = []
    if os.path.exists(output_path):
        try:
            with open(output_path, 'r', encoding='utf-8') as f:
                results = json.load(f)
            print(f"已載入 {len(results)} 筆現有資料")
        except Exception as e:
            print(f"載入現有資料時出錯: {e}")
    
    # 初始化線程安全的資源
    lock = threading.Lock()
    url_queue = queue.Queue()
    
    # 將URL加入佇列
    for url in post_urls:
        # 檢查URL是否包含已處理過的貼文ID
        post_id = extract_post_id_from_url(url)
        if processed_post_ids and post_id in processed_post_ids:
            print(f"跳過已處理過的貼文: {post_id}")
            continue
        url_queue.put(url)
    
    # 添加結束標記
    for _ in range(num_threads):
        url_queue.put(None)
    
    failed_log_path = os.path.join(os.path.dirname(output_path), 'failed.json')
    threads = []
    
    # 啟動工作執行緒
    for _ in range(num_threads):
        t = threading.Thread(
            target=crawl_worker, 
            args=(url_queue, cookies, headless, results, lock, failed_log_path, name, last_crawled_time), 
            daemon=True
        )
        threads.append(t)
        t.start()
    
    # 等待所有URL處理完成
    for t in threads:
        t.join()
    
    # 儲存結果
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f'已儲存 {output_path}，共 {len(results)} 筆資料')

def crawl_threads_all_in_one(
    name,
    output_dir='./threads',
    headless=True,
    num_threads=4,
    ext_driver=None,
    ext_cookies=None,
    last_crawled_time=None
):
    """
    一行完成 threads 登入、搜尋、取得 post_urls 並多執行緒爬取所有貼文，支援增量式更新
    
    參數:
        name: 要搜尋的關鍵字
        output_dir: 輸出目錄
        headless: 是否使用無界面模式
        num_threads: 執行緒數量
        ext_driver: 外部提供的 WebDriver 實例
        ext_cookies: 外部提供的 cookies
        last_crawled_time: 上次爬取的時間點 (datetime 物件)
    """
    options = Options()
    if headless:
        options.add_argument('--headless')
        options.add_argument('--mute-audio')
    service = Service(ChromeDriverManager().install())
    if ext_driver is not None:
        driver = ext_driver
    else:
        driver = webdriver.Chrome(service=service, options=options)
    try:
        if ext_cookies is not None:
            set_cookies_to_driver(driver, ext_cookies)
        else:
            login_to_threads(driver, THREADS_EMAIL, THREADS_PASSWORD)
            time.sleep(10) # 給予足夠時間登入完成
        search_in_threads(driver, name)
        post_urls = scrape_post_urls(driver, max_scroll_attempts=10)
        
        # 如果存在上次爬取時間，嘗試載入先前爬取的貼文列表以進行對比
        processed_post_ids = set()
        if last_crawled_time:
            print(f"增量式更新模式，過濾上次爬取（{last_crawled_time}）之前的貼文")
            # 嘗試載入先前的資料以檢查已處理的貼文ID
            try:
                output_path = os.path.join(output_dir, f'threads_{name}.json')
                if os.path.exists(output_path):
                    with open(output_path, 'r', encoding='utf-8') as f:
                        previous_data = json.load(f)
                        for post in previous_data:
                            if 'threads_post_id' in post:
                                processed_post_ids.add(post['threads_post_id'])
                    print(f"已載入 {len(processed_post_ids)} 個先前處理過的貼文ID")
            except Exception as e:
                print(f"載入先前資料時出錯: {e}")
        
        # 儲存 post_urls 到 href/threads
        href_dir = os.path.join(os.path.dirname(output_dir), 'href', 'threads')
        os.makedirs(href_dir, exist_ok=True)
        post_urls_path = os.path.join(href_dir, f'threads_{name}_post_urls.json')
        with open(post_urls_path, 'w', encoding='utf-8') as f:
            json.dump(post_urls, f, ensure_ascii=False, indent=2)
        
        cookies = ext_cookies if ext_cookies is not None else get_logged_in_cookies(driver)
        out_path = os.path.join(output_dir, f'threads_{name}.json')
        multi_thread_crawl_posts(post_urls, cookies, out_path, headless=headless, num_threads=num_threads, name=name, 
                                last_crawled_time=last_crawled_time, processed_post_ids=processed_post_ids)
    finally:
        if ext_driver is None:
            driver.quit()

if __name__ == '__main__':
    # 設置為單執行緒以方便調試，如果需要多執行緒，請將 num_threads 改回你想要的值
    crawl_threads_all_in_one('謝國樑', num_threads=4)
