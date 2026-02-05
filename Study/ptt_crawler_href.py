import os
import json
import time
import random
import traceback
import re
from datetime import datetime
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager
import argparse

# Try to import from local json_utils, fallback if needed
try:
    from json_utils import append_json_data, read_json_file, write_json_file
except ImportError:
    # Basic fallback implementations if json_utils missing in path
    def read_json_file(filepath, default=None):
        if not os.path.exists(filepath): return default
        try:
            with open(filepath, 'r', encoding='utf-8') as f: return json.load(f)
        except: return default

    def write_json_file(filepath, data):
        with open(filepath, 'w', encoding='utf-8') as f: json.dump(data, f, ensure_ascii=False, indent=2)

def setup_driver(headless=True):
    options = webdriver.ChromeOptions()
    if headless: options.add_argument("--headless=new")
    
    # Stability and Anti-Detection
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option('useAutomationExtension', False)
    
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)
    driver.implicitly_wait(10)
    return driver

def handle_age_verification(driver):
    try:
        if "我同意，我已年滿十八歲" in driver.page_source or "18 years old" in driver.page_source:
             print("Found age verification.")
        else:
             return True

        btn = driver.find_element(By.NAME, "yes")
        btn.click()
        return True
    except:
        # PTT sometimes has different buttons
        try:
            btn = driver.find_element(By.XPATH, "//button[contains(text(), '我同意')]")
            btn.click()
            return True
        except:
            pass
    return True

def extract_links(driver, search_term, board_name='Gossiping'):
    try:
        # Find article links
        elements = driver.find_elements(By.XPATH, f'//a[contains(@href, "/bbs/{board_name}/M.")]')
        href_list = [element.get_attribute('href') for element in elements]
        
        current_dir = os.path.dirname(os.path.abspath(__file__))
        href_dir = os.path.join(current_dir, "href", "ptt")
        os.makedirs(href_dir, exist_ok=True)
        json_filename = os.path.join(href_dir, f"{search_term}.json")
        
        # Load existing
        existing_data = read_json_file(json_filename, [])
        existing_urls = set()
        for item in existing_data:
            if isinstance(item, dict): existing_urls.add(item.get('url'))
            else: existing_urls.add(item)
            
        new_entries = []
        for url in href_list:
            if url not in existing_urls:
                # Parse date from URL for filtering
                url_match = re.search(r'M\.(\d+)\.A\.([A-Za-z0-9]+)\.html', url)
                if url_match:
                    timestamp = int(url_match.group(1))
                    post_date = datetime.fromtimestamp(timestamp).strftime('%Y-%m-%d')
                else:
                    post_date = datetime.now().strftime('%Y-%m-%d')

                new_entries.append({
                    'url': url,
                    'post_time': post_date,
                    'added_time': datetime.now().strftime('%Y-%m-%d'),
                    'status': '' # Empty means not crawled
                })
        
        if new_entries:
            existing_data.extend(new_entries)
            write_json_file(json_filename, existing_data)
            print(f"   Saved {len(new_entries)} new links to {json_filename}")
            
        return len(href_list), json_filename
    except Exception as e:
        print(f"Error extracting links: {e}")
        return 0, None

def btn_next(driver):
    try:
        # PTT Previous Page is actually "Older" posts, which is what we want when traversing back
        # But 'search' result pagination: 'Previous' page might be what we want? 
        # Actually in search results:
        # <a class="btn wide" href="/bbs/Gossiping/search?page=2&q=...">‹ 上頁</a>
        prev_button = driver.find_element(By.LINK_TEXT, "‹ 上頁")
        href_value = prev_button.get_attribute('href')
        if not href_value: return False
        prev_button.click()
        return True
    except:
        return False

def fetch_ptt_links(driver, search_term, max_pages=50, board_name='Gossiping'):
    print(f"🔍 Searching PTT for '{search_term}' in board '{board_name}'...")
    
    # User requested: Go to Index -> Select Board -> Search
    try:
        driver.get("https://www.ptt.cc/bbs/index.html")
        print("開啟 PTT 頁面，等待 3 秒...")
        time.sleep(3)
        
        # 根據版名選擇
        if board_name != 'Gossiping':
            try:
                # 嘗試點擊指定版面
                element = driver.find_element(By.XPATH, f"//div[@class='board-name' and text()='{board_name}']/..")
                element.click()
                print(f"進入版面: {board_name}")
            except:
                print(f"無法在首頁找到版面 {board_name}，嘗試直接導航")
                driver.get(f"https://www.ptt.cc/bbs/{board_name}/index.html")
        else:
            # 預設 Gossiping (八卦版)
            try:
                 driver.find_element(By.CLASS_NAME, "board-name").click() 
            except:
                 driver.get("https://www.ptt.cc/bbs/Gossiping/index.html")

        time.sleep(3)
        handle_age_verification(driver)
        time.sleep(1)
        
        # 確保在版面內
        if board_name not in driver.current_url and "index.html" not in driver.current_url:
             print(f"似乎未成功進入版面，嘗試直接連結: https://www.ptt.cc/bbs/{board_name}/index.html")
             driver.get(f"https://www.ptt.cc/bbs/{board_name}/index.html")
             time.sleep(3)
             handle_age_verification(driver)

        # 搜尋
        search_input = WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "input.query"))
        )
        search_input.clear()
        search_input.send_keys(search_term)
        search_input.send_keys(Keys.RETURN)
        print("搜尋後等待 3 秒...")
        time.sleep(3)

    except Exception as e:
        print(f"❌ Initialization failed: {e}")
        return 0, None
    
    total_links = 0
    page = 0
    final_json_path = None
    
    while page < max_pages:
        page += 1
        count, json_path = extract_links(driver, search_term, board_name)
        if json_path: final_json_path = json_path
        total_links += count
        
        print(f"   Page {page}: Found {count} links.")
        
        if not btn_next(driver):
            print("   No more pages.")
            break
        time.sleep(random.uniform(2, 4)) # Increased random wait
        
    return total_links, final_json_path

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", help="Search keyword (e.g., 黃國昌)")
    parser.add_argument("--board", default="Stock", help="Board name")
    parser.add_argument("--pages", type=int, default=5, help="Max pages")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    
    driver = setup_driver(headless=args.headless)
    try:
        fetch_ptt_links(driver, args.target, args.pages, args.board)
    finally:
        driver.quit()
