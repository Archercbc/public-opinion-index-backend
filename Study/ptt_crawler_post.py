import os
import json
import time
import random
import traceback
import re
import queue
import threading
from threading import Lock
from datetime import datetime
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
import argparse
import hashlib

# Try to import from local json_utils
try:
    from json_utils import append_json_data, read_json_file, append_crawler_data, write_json_file
except ImportError:
    # Fallback
    def read_json_file(filepath, default=None):
        if not os.path.exists(filepath): return default
        try:
             with open(filepath, 'r', encoding='utf-8') as f: return json.load(f)
        except: return default
    def append_crawler_data(platform, name, data, subfolder):
        # Simplified write
        path = os.path.join(os.path.dirname(__file__), "data", platform, subfolder, f"{name}.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f: old = json.load(f)
        else: old = []
        old.extend(data)
        with open(path, 'w', encoding='utf-8') as f: json.dump(old, f, ensure_ascii=False, indent=2)
        return True

def setup_driver(headless=True, thread_id=None):
    options = webdriver.ChromeOptions()
    if headless: options.add_argument("--headless=new")
    
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920,1080")
    
    # Mute audio
    options.add_argument("--mute-audio")
    
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)
    return driver

def handle_age_verification(driver):
    try:
        if "我同意，我已年滿十八歲" in driver.page_source:
             driver.find_element(By.NAME, "yes").click()
    except: pass

def scrape_ptt_comments_with_title(driver, url):
    print(f"DEBUG: Visiting {url}")
    try:
        driver.get(url)
        time.sleep(3) # Wait for load
        handle_age_verification(driver)
        
        # Parse Post Content
        meta_elements = driver.find_elements(By.CSS_SELECTOR, ".article-meta-value")
        print(f"DEBUG: Found {len(meta_elements)} meta elements")
        
        title = None
        author = None
        post_date = None
        
        # Meta 0=Author, 1=Board, 2=Title, 3=Time
        for i, meta in enumerate(meta_elements):
             text = meta.text.strip()
             print(f"DEBUG: Meta [{i}] = {text}")
             if i == 0: 
                 author = text
                 print(f"DEBUG: Extracted Author: {author}")
             if i == 2: 
                 title = text
                 print(f"DEBUG: Extracted Title: {title}")
             if i == 3: 
                 post_date = text
                 print(f"DEBUG: Extracted Date: {post_date}")
        
        # Fallback Title Extraction
        if not title:
            # Try to infer title if index method failed (rare)
            pass

        # Get content
        try:
            main_content_elem = driver.find_element(By.ID, "main-content")
            main_content = main_content_elem.text[:50] + "..." # Preview
            print(f"DEBUG: Found Main Content (Preview): {main_content}")
        except:
            print("DEBUG: ❌ Main content not found!")
            main_content = ""

        # Get Comments (Push)
        pushes = driver.find_elements(By.CSS_SELECTOR, ".push")
        print(f"DEBUG: Found {len(pushes)} push elements (comments)")
        comments = []
        
        for i, p in enumerate(pushes):
            try:
                user = p.find_element(By.CSS_SELECTOR, ".push-userid").text.strip()
                content = p.find_element(By.CSS_SELECTOR, ".push-content").text.strip().lstrip(": ")
                ip_time = p.find_element(By.CSS_SELECTOR, ".push-ipdatetime").text.strip()
                
                # Split Date and Time using Regex
                # e.g., "114.47.11.100 02/04 13:39" -> Date: 02/04, Time: 13:39
                date_part = ""
                time_part = ""
                
                d_match = re.search(r'(\d{1,2}/\d{1,2})', ip_time)
                t_match = re.search(r'(\d{1,2}:\d{1,2})', ip_time)
                
                if d_match: date_part = d_match.group(1)
                elif "/" in ip_time: date_part = ip_time.split(" ")[-2] # Fallback
                
                if t_match: time_part = t_match.group(1)
                elif ":" in ip_time: time_part = ip_time.split(" ")[-1] # Fallback
                
                # Generate Unique ID
                unique_str = f"{url}{user}{content}{ip_time}"
                comment_id = hashlib.md5(unique_str.encode('utf-8')).hexdigest()

                comments.append({
                    "ptt_comment_id": comment_id,
                    "comment_user": user,
                    "comment_content": content,
                    "comment_date": ip_time,
                    "date": date_part, # Requested: 日期
                    "time": time_part, # Requested: 時間
                    "platform": "PTT",
                    "post_title": title,
                    "url": url
                })
            except Exception as e: 
                continue
            
        print(f"DEBUG: Successfully parsed {len(comments)} comments from {url}")
        return comments
    except Exception as e:
        print(f"Error scraping {url}: {e}")
        traceback.print_exc()
        return []

# Thread Worker
url_queue = queue.Queue()
results_lock = Lock()
all_comments = []

# Global flag for headless, default False for debug as requested
USE_HEADLESS = False 

def worker(wid):
    driver = setup_driver(headless=USE_HEADLESS, thread_id=wid)
    print(f"Worker {wid} started (Headless={USE_HEADLESS}).")
    
    while True:
        try:
            url = url_queue.get(timeout=3)
        except queue.Empty:
            break
            
        comments = scrape_ptt_comments_with_title(driver, url)
        if comments:
            with results_lock:
                all_comments.extend(comments)
        
        url_queue.task_done()
        time.sleep(1)
        
    driver.quit()

def crawl_posts(target_name, max_links=None, threads=3, headless=False):
    global USE_HEADLESS
    USE_HEADLESS = headless
    
    # Load hrefs
    href_file = os.path.join(os.path.dirname(__file__), "href", "ptt", f"{target_name}.json")
    if not os.path.exists(href_file):
        print(f"No href file found for {target_name}. Run ptt_crawler_href.py first.")
        return

    data = read_json_file(href_file)
    urls = []
    for item in data:
        u = item.get('url') if isinstance(item, dict) else item
        urls.append(u)
        
    if max_links: urls = urls[:max_links]
    
    print(f"Found {len(urls)} links to crawl. Processing with {threads} threads...")
    
    for u in urls: url_queue.put(u)
    
    ts = []
    for i in range(threads):
        t = threading.Thread(target=worker, args=(i,))
        t.start()
        ts.append(t)
        
    for t in ts: t.join()
    
    # Save Results
    if all_comments:
        append_crawler_data("ptt", target_name, all_comments, "legislator")
        print(f"✅ Saved {len(all_comments)} comments to data/ptt/legislator/{target_name}.json")
    else:
        print("⚠️ No comments extracted.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", help="Target name (e.g., 黃國昌)")
    parser.add_argument("--limit", type=int, default=None, help="Max links to verify")
    parser.add_argument("--threads", type=int, default=1, help="Thread count (Default 1 for debug)")
    parser.add_argument("--headless", action="store_true", help="Run headless")
    args = parser.parse_args()
    
    # If user doesn't specify --headless, it defaults to False (Browser Visible)
    # The 'headless' arg in crawl_posts will take args.headless
    crawl_posts(args.target, args.limit, args.threads, args.headless)
