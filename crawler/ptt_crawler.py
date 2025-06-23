import os
import json
import time
import random
import traceback
import re
import threading
import queue
from datetime import datetime, timedelta
from threading import Lock
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager

def setup_driver():
    chrome_options = Options()
    chrome_options.add_argument("--headless")
    chrome_options.add_argument('--ignore-certificate-errors')
    chrome_options.add_argument('--ignore-ssl-errors')
    chrome_options.add_argument("--headless")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-extensions")
    chrome_options.add_argument("--disable-infobars")
    chrome_options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36")
    chrome_options.add_argument("--window-size=1920,1080")
    chrome_options.add_argument("--log-level=3")
    service = Service(ChromeDriverManager().install())
    return webdriver.Chrome(service=service, options=chrome_options)

def handle_age_verification(driver):
    try:
        button = WebDriverWait(driver, 5).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "body > div.bbs-screen.bbs-content.center.clear > form > div:nth-child(2) > button"))
        )
        button.click()
        time.sleep(1)
        return True
    except (TimeoutException, Exception):
        return False

def search_article(driver, input_name):
    try:
        driver.get("https://www.ptt.cc/bbs/Gossiping/index.html")
        handle_age_verification(driver)
        time.sleep(1)
        search_input = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "input.query"))
        )
        search_input.clear()
        search_input.send_keys(input_name)
        search_input.send_keys(Keys.RETURN)
        time.sleep(3)
        return True
    except Exception:
        return False

def btn_next(driver):
    try:
        prev_button = driver.find_element(By.LINK_TEXT, "‹ 上頁")
        href_value = prev_button.get_attribute('href')
        if not href_value:
            return False
        prev_button.click()
        time.sleep(0.5)
        return True
    except (NoSuchElementException, Exception):
        return False

def extract_links(driver, search_term):
    try:
        elements = driver.find_elements(By.XPATH, '//a[contains(@href, "/bbs/Gossiping/M.")]')
        href_list = [element.get_attribute('href') for element in elements]
        today = datetime.now().strftime("%Y%m%d")
        json_filename = f"href/ptt/ptt_{search_term}_{today}_href.json"
        os.makedirs(os.path.dirname(json_filename), exist_ok=True)
        existing_urls = []
        if os.path.exists(json_filename):
            try:
                with open(json_filename, 'r', encoding='utf-8') as f:
                    existing_urls = json.load(f)
            except Exception:
                existing_urls = []
        all_urls = list(set(existing_urls + href_list))
        with open(json_filename, 'w', encoding='utf-8') as f:
            json.dump(all_urls, f, ensure_ascii=False, indent=4)
        return len(href_list), json_filename
    except Exception as e:
        print(f"提取連結時發生錯誤: {e}")
        return 0, None

def fetch_ptt_links(driver, search_term):
    total_links = 0
    page_count = 0
    json_filename = None
    while True:
        links_found, current_filename = extract_links(driver, search_term)
        if current_filename:
            json_filename = current_filename
        total_links += links_found
        page_count += 1
        if not btn_next(driver):
            break
        time.sleep(random.uniform(1, 2))
    return total_links, json_filename

def read_urls_from_json(json_filename):
    if not os.path.exists(json_filename):
        return []
    try:
        with open(json_filename, 'r', encoding='utf-8') as f:
            urls = json.load(f)
        unique_urls = list(set(urls))
        return unique_urls
    except Exception as e:
        print(f"讀取JSON文件時發生錯誤: {e}")
        return []

def scrape_ptt_comments_with_title(driver, url):
    driver.get(url)
    time.sleep(1)
    handle_age_verification(driver)
    data_list = []
    
    # 從 URL 中提取 PTT 文章的唯一識別碼
    ptt_post_id = None
    url_match = re.search(r'M\.(\d+)\.A\.([A-Za-z0-9]+)\.html', url)
    if url_match:
        ptt_post_id = f"{url_match.group(1)}.{url_match.group(2)}"
    
    try:
        # 1. 首先嘗試從文章資訊中獲取年份和發文日期
        meta_elements = driver.find_elements(By.CSS_SELECTOR, ".article-meta-value")
        title = None
        post_year = None
        post_date = None
        author = None
        
        for i, meta_element in enumerate(meta_elements):
            text = meta_element.text
            # 找作者 (通常在第一個 meta-value)
            if i == 0:
                author = text
                
            # 找標題 (通常在第二個 meta-value)
            if i == 1 or any(tag in text for tag in ['[問卦]', '新聞', '討論', '爆卦']):
                title = text
            
            # 找發文時間 (通常在第四個 meta-value)
            if i == 3:  # 第四個元素通常是時間
                # 嘗試從完整日期中提取年份和月份
                full_date_match = re.search(r'(\w{3})\s+(\d+)\s+(\d+):(\d+):(\d+)\s+(\d{4})', text)
                if full_date_match:
                    post_year = int(full_date_match.group(6))
                    # 將月份名稱轉換為數字 (例如：Jun -> 6)
                    month_name = full_date_match.group(1)
                    month_map = {'Jan': 1, 'Feb': 2, 'Mar': 3, 'Apr': 4, 'May': 5, 'Jun': 6, 
                                'Jul': 7, 'Aug': 8, 'Sep': 9, 'Oct': 10, 'Nov': 11, 'Dec': 12}
                    post_month = month_map.get(month_name, 0)
                    post_day = int(full_date_match.group(2))
                    post_hour = int(full_date_match.group(3))
                    post_minute = int(full_date_match.group(4))
                    post_second = int(full_date_match.group(5))
                    
                    try:
                        post_date = datetime(post_year, post_month, post_day, post_hour, post_minute, post_second)
                    except ValueError:
                        # 日期無效，使用當前日期
                        post_date = datetime.now()
                else:
                    # 如果沒有完整日期，嘗試只提取年份
                    year_match = re.search(r'\b\d{4}\b', text)
                    if year_match:
                        post_year = int(year_match.group())
        
        # 取得當前日期用於驗證
        current_date = datetime.now()
        current_year = current_date.year
        
        # 如果找不到年份，使用當前年份
        if not post_year:
            post_year = current_year
            
        # 如果找不到貼文日期，設為當年1月1日
        if not post_date:
            post_date = datetime(post_year, 1, 1)
        
        # 3. 處理推文 - 移除發信站過濾邏輯
        push_elements = driver.find_elements(By.CSS_SELECTOR, ".push")
        for push_element in push_elements:
            user_elements = push_element.find_elements(By.CSS_SELECTOR, ".f3.hl.push-userid")
            context_elements = push_element.find_elements(By.CSS_SELECTOR, ".f3.push-content")
            time_elements = push_element.find_elements(By.CSS_SELECTOR, ".push-ipdatetime")
            tag_elements = push_element.find_elements(By.CSS_SELECTOR, ".hl.push-tag")
            
            for tag_element, user_element, context_element, time_element in zip(
                tag_elements, user_elements, context_elements, time_elements
            ):
                tag_text = tag_element.text
                user_text = user_element.text
                content_text = context_element.text
                time_text = time_element.text
                
                # 4. 解析日期 - 格式通常是 "IP 月/日 時:分"
                date_match = re.search(r'(\d{1,2})/(\d{1,2})', time_text)
                time_match = re.search(r'(\d{1,2}):(\d{1,2})', time_text)
                
                comment_date = None
                comment_timestamp = None
                if date_match:
                    month, day = int(date_match.group(1)), int(date_match.group(2))
                    
                    # 直接過濾掉月份大於貼文時間的留言
                    if post_date and month > post_date.month:
                        print(f"跳過月份大於貼文時間的留言: {month}/{day}, 用戶: {user_text}, 貼文月份: {post_date.month}")
                        continue
                    
                    # 檢查日期是否合法
                    try:
                        # 先假設使用文章發布年份
                        hour, minute = 0, 0
                        if time_match:
                            hour = int(time_match.group(1))
                            minute = int(time_match.group(2))
                            
                        proposed_date = datetime(post_year, month, day, hour, minute)
                        
                        # 處理年份邊界問題
                        # 如果月份是12月且當前月份是1月，可能是去年的推文
                        if month == 12 and current_date.month == 1:
                            proposed_date = datetime(post_year-1, month, day, hour, minute)
                        # 如果月份是1月且當前月份是12月，可能是明年的推文
                        elif month == 1 and current_date.month == 12:
                            proposed_date = datetime(post_year+1, month, day, hour, minute)
                        
                        # 檢查日期是否在未來
                        if proposed_date > current_date:
                            # 日期在未來，直接跳過
                            print(f"跳過未來日期留言: {month}/{day}, 用戶: {user_text}")
                            continue
                        
                        comment_date = proposed_date
                        comment_timestamp = comment_date.timestamp()
                        date = f"{proposed_date.year}/{month:02d}/{day:02d} {hour:02d}:{minute:02d}"
                    except ValueError:
                        # 無效日期（如2月30日），跳過
                        print(f"跳過無效日期留言: {month}/{day}, 用戶: {user_text}")
                        continue
                else:
                    # 無法解析日期，使用空字串
                    date = ""
                
                # 5. 提取IP地址
                ip_address = time_text.split()[0] if time_text.split() else ""
                
                # 6. 生成留言的唯一 ID
                comment_id = None
                if ptt_post_id and user_text and comment_date:
                    # 以 "文章ID-用戶-留言時間" 為留言唯一識別碼
                    comment_id = f"{ptt_post_id}-{user_text}-{comment_date.strftime('%Y%m%d%H%M')}"
                
                # 7. 添加到數據列表
                if tag_text == "→ " and data_list:
                    data_list[-1].setdefault("回覆", []).append({
                        "用戶": user_text,
                        "留言": content_text,
                        "日期": date,
                        "IP地址": ip_address,
                        "ptt_comment_id": comment_id,
                        "timestamp": comment_timestamp
                    })
                else:
                    data_list.append({
                        "標籤": tag_text,
                        "用戶": user_text,
                        "標題": title,
                        "留言": content_text,
                        "日期": date,
                        "IP地址": ip_address,
                        "ptt_post_id": ptt_post_id,
                        "ptt_comment_id": comment_id,
                        "timestamp": comment_timestamp,
                        "post_date": post_date.strftime("%Y-%m-%d %H:%M:%S") if post_date else None,
                        "author": author,
                        "url": url,
                        "回覆": []
                    })
        return data_list
    except Exception as e:
        print(f"抓取留言時發生錯誤: {e}")
        traceback.print_exc()
        return []
    
# 全域變數和鎖定以保證線程安全
url_queue = queue.Queue()
processed_urls = set()
url_lock = Lock()
data_lock = Lock()
combined_data = []

def worker_function(worker_id):
    thread_driver = setup_driver()
    count = 0
    try:
        while True:
            try:
                url = url_queue.get(timeout=5)
            except queue.Empty:
                break
            with url_lock:
                if url in processed_urls:
                    url_queue.task_done()
                    continue
                processed_urls.add(url)
            try:
                data = scrape_ptt_comments_with_title(thread_driver, url)
                if data:
                    with data_lock:
                        combined_data.extend(data)
                    count += 1
                time.sleep(random.uniform(1, 3))
            except Exception:
                pass
            finally:
                url_queue.task_done()
    except Exception:
        pass
    finally:
        thread_driver.quit()

def scrape_and_save_ptt_data(urls, search_term, output_dir="./pttdata", num_threads=4, existing_data=None):
    """
    多執行緒抓取 PTT 文章及留言，並儲存為 JSON 檔案
    
    參數:
        urls: 要抓取的 URL 列表
        search_term: 搜尋關鍵字
        output_dir: 輸出目錄
        num_threads: 執行緒數量
        existing_data: 現有的資料，用於合併
    
    返回:
        輸出文件的路徑
    """
    global url_queue, processed_urls, combined_data
    url_queue = queue.Queue()
    processed_urls = set()
    combined_data = []
    os.makedirs(output_dir, exist_ok=True)
    today = datetime.now().strftime("%Y%m%d")
    output_filename = f"ptt_{search_term}.json"
    output_path = os.path.join(output_dir, output_filename)
    
    for url in urls:
        url_queue.put(url)
        
    threads = []
    for i in range(num_threads):
        thread = threading.Thread(target=worker_function, args=(i+1,))
        thread.daemon = True
        thread.start()
        threads.append(thread)
        
    for t in threads:
        t.join()
    
    # 如果有現有數據，合併
    if existing_data and isinstance(existing_data, list):
        combined_data.extend(existing_data)
    
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(combined_data, f, ensure_ascii=False, indent=4)
        
    return output_path

def crawl_ptt(name, num_threads=8, last_crawled_time=None):
    """
    爬取 PTT 特定關鍵字的文章和留言，支援增量式更新
    
    參數:
        name: 要搜尋的關鍵字
        num_threads: 使用的執行緒數量
        last_crawled_time: 上次爬取的時間點 (datetime 物件)，如果提供，只爬取此時間後的文章
    
    返回:
        (url_json_file, data_json_file): URL 檔案路徑和資料檔案路徑
    """
    href_dir = "href/ptt"
    output_dir = "./pttdata"
    today = datetime.now().strftime("%Y%m%d")
    url_json_file = f"{href_dir}/ptt_{name}_href.json"
    data_json_file = f"{output_dir}/ptt_{name}.json"
    
    # 讀取已存在的資料，用於檢查重複和增量更新
    existing_data = []
    processed_post_ids = set()
    
    if os.path.exists(data_json_file):
        try:
            with open(data_json_file, 'r', encoding='utf-8') as f:
                existing_data = json.load(f)
                # 提取已處理的貼文 ID
                for item in existing_data:
                    if isinstance(item, dict) and "ptt_post_id" in item and item["ptt_post_id"]:
                        processed_post_ids.add(item["ptt_post_id"])
            print(f"已從 {data_json_file} 中讀取 {len(existing_data)} 條記錄，{len(processed_post_ids)} 個唯一貼文 ID")
        except Exception as e:
            print(f"讀取現有資料時發生錯誤: {e}")
    
    # 轉換 last_crawled_time 為時間戳記
    last_timestamp = None
    if last_crawled_time:
        if isinstance(last_crawled_time, str):
            try:
                last_crawled_time = datetime.fromisoformat(last_crawled_time)
                last_timestamp = last_crawled_time.timestamp()
            except:
                pass
        elif isinstance(last_crawled_time, datetime):
            last_timestamp = last_crawled_time.timestamp()
    
    # 計算一個月前的時間戳記，用於判斷是否需要重新檢查
    one_month_ago = (datetime.now() - timedelta(days=30)).timestamp()
    
    main_driver = setup_driver()
    try:
        if not search_article(main_driver, name):
            return url_json_file, data_json_file
            
        _, json_filename = fetch_ptt_links(main_driver, name)
        if json_filename:
            url_json_file = json_filename
            
        all_urls = read_urls_from_json(url_json_file)
        if not all_urls:
            return url_json_file, data_json_file
        
        # 過濾需要處理的 URL
        filtered_urls = []
        for url in all_urls:
            url_match = re.search(r'M\.(\d+)\.A\.([A-Za-z0-9]+)\.html', url)
            if url_match:
                post_id = f"{url_match.group(1)}.{url_match.group(2)}"
                # 如果沒有處理過此貼文，或是貼文在一個月內且需要重新檢查
                if post_id not in processed_post_ids:
                    filtered_urls.append(url)
                # 如果有指定 last_crawled_time，可以根據貼文的時間戳記進行過濾
                # 這裡需要先獲取貼文的時間戳記，由於需要訪問網頁，暫不實現
                
        print(f"找到 {len(all_urls)} 個 URL，其中 {len(filtered_urls)} 個是新的，需要處理")
        
        if filtered_urls:
            # 處理新的 URL 並與現有資料合併
            output_file = scrape_and_save_ptt_data(filtered_urls, name, output_dir, num_threads, existing_data if len(processed_post_ids) > 0 else None)
            return url_json_file, output_file
        else:
            print(f"沒有新的 URL 需要處理，保留現有資料 {data_json_file}")
            return url_json_file, data_json_file
    except Exception as e:
        print(f"發生錯誤: {e}")
        traceback.print_exc()
        return url_json_file, data_json_file
    finally:
        main_driver.quit()

if __name__ == "__main__":
    crawl_ptt('葉元之', num_threads=8) 