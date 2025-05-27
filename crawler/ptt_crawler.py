import os
import json
import time
import random
import traceback
import re
import threading
import queue
from datetime import datetime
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
    try:
        meta_elements = driver.find_elements(By.CSS_SELECTOR, ".article-meta-value")
        title = None
        year = None
        for meta_element in meta_elements:
            text = meta_element.text
            if any(tag in text for tag in ['[問卦]', '新聞', '討論', '爆卦']):
                title = text
            year_match = re.search(r'\b\d{4}\b', text)
            if year_match:
                year = year_match.group()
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
                date_match = re.search(r'\d{2}/\d{2}', time_text)
                date = f"{year}/{date_match.group()}" if date_match and year else ""
                ip_address = time_text.split()[0] if time_text.split() else ""
                if tag_text == "→ " and data_list:
                    data_list[-1].setdefault("回覆", []).append({
                        "用戶": user_text,
                        "留言": content_text,
                        "日期": date,
                        "IP地址": ip_address
                    })
                else:
                    data_list.append({
                        "標籤": tag_text,
                        "用戶": user_text,
                        "標題": title,
                        "留言": content_text,
                        "日期": date,
                        "IP地址": ip_address,
                        "回覆": []
                    })
        return data_list
    except Exception:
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

def scrape_and_save_ptt_data(urls, search_term, output_dir="./pttdata", num_threads=4):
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
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(combined_data, f, ensure_ascii=False, indent=4)
    return output_path

def crawl_ptt(name, num_threads=8):
    href_dir = "href/ptt"
    output_dir = "./pttdata"
    today = datetime.now().strftime("%Y%m%d")
    url_json_file = f"{href_dir}/ptt_{name}_href.json"
    data_json_file = f"{output_dir}/ptt_{name}.json"
    main_driver = setup_driver()
    try:
        if not search_article(main_driver, name):
            return
        _, json_filename = fetch_ptt_links(main_driver, name)
        if json_filename:
            url_json_file = json_filename
        unique_urls = read_urls_from_json(url_json_file)
        if not unique_urls:
            return url_json_file, None
        output_file = scrape_and_save_ptt_data(unique_urls, name, output_dir, num_threads)
        return url_json_file, output_file
    except Exception as e:
        print(f"發生錯誤: {e}")
        traceback.print_exc()
        return url_json_file, None
    finally:
        main_driver.quit()

if __name__ == "__main__":
    crawl_ptt('葉元之', num_threads=8) 