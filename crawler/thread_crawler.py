#!/usr/bin/env python3
"""
Threads 爬蟲模組 - 修復版本
支援兩階段爬取：單執行緒收集 URL，多執行緒爬取內容
"""

from dotenv import load_dotenv
load_dotenv()
import os
import json
import time
import random
import threading
import queue
import tempfile
import shutil
from datetime import datetime, timedelta
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, SessionNotCreatedException
from webdriver_manager.chrome import ChromeDriverManager
from bs4 import BeautifulSoup
import re

try:
    from .webdriver_pool import WebDriverPool
except ImportError:
    from webdriver_pool import WebDriverPool

THREADS_EMAIL = os.environ.get('THREADS_EMAIL')
THREADS_PASSWORD = os.environ.get('THREADS_PASSWORD')

def initialize_driver(headless=False, retries=3, thread_id=None):
    """建立Chrome瀏覽器驅動 - 修復版本"""
    for attempt in range(retries):
        temp_dir = None
        try:
            temp_dir = tempfile.mkdtemp(prefix=f"threads_crawler_{thread_id or 'main'}_")
            print(f"使用臨時目錄: {temp_dir}")
            
            options = Options()
            if headless:
                options.add_argument("--headless=new")
                print("headless mode")
            
            # 基本穩定性選項
            options.add_argument('--no-sandbox')
            options.add_argument("--disable-dev-shm-usage")
            options.add_argument("--disable-gpu")
            options.add_argument("--disable-extensions")
            options.add_argument("--disable-web-security")
            
            # 基本穩定性選項（保留必要的）
            options.add_argument("--disable-background-timer-throttling")
            options.add_argument("--disable-backgrounding-occluded-windows")
            options.add_argument("--disable-renderer-backgrounding")
            options.add_argument("--disable-default-apps")
            options.add_argument("--disable-sync")
            options.add_argument("--disable-translate")
            options.add_argument("--disable-logging")
            options.add_argument("--disable-component-update")
            options.add_argument("--disable-hang-monitor")
            
            # 記憶體優化
            options.add_argument("--memory-pressure-off")
            options.add_argument("--max_old_space_size=4096")
            
            # 端口和目錄設置
            port = 9222 + (thread_id or 0) % 1000
            options.add_argument(f"--remote-debugging-port={port}")
            options.add_argument(f"--user-data-dir={temp_dir}")
            options.add_argument(f"--disk-cache-dir={os.path.join(temp_dir, 'cache')}")
            
            # 用戶代理和視窗設置
            options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
            options.add_argument("--window-size=1920,1080")
            
            # 強制關閉現有Chrome進程
            try:
                os.system("taskkill /f /im chrome.exe >nul 2>&1")
                os.system("taskkill /f /im chromedriver.exe >nul 2>&1")
                time.sleep(2)
            except:
                pass
            
            service = Service(ChromeDriverManager().install())
            service.start()
            
            driver = webdriver.Chrome(service=service, options=options)
            driver._temp_dir = temp_dir
            
            # 設置頁面載入超時
            driver.set_page_load_timeout(60)
            driver.implicitly_wait(10)
            
            print(f"成功建立Threads爬蟲Chrome瀏覽器驅動 (執行緒ID: {thread_id or 'main'})")
            return driver
            
        except Exception as e:
            print(f"建立瀏覽器驅動失敗 (嘗試 {attempt + 1}/{retries}): {e}")
            if temp_dir and os.path.exists(temp_dir):
                try:
                    shutil.rmtree(temp_dir, ignore_errors=True)
                except:
                    pass
            if attempt == retries - 1:
                raise
            time.sleep(3)  # 增加等待時間

def login_to_threads(driver, username, password):
    """登入 Threads 平台"""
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
        
        # 獲取並返回 cookies
        cookies = driver.get_cookies()
        print(f"✅ 成功獲取 {len(cookies)} 個 cookies")
        return cookies
        
    except Exception as e:
        print(f"登入過程中出現問題: {e}")
        return []

def search_in_threads(driver, input_name):
    """在 Threads 中搜尋關鍵字"""
    try:
        driver.get("https://www.threads.net/search")
        time.sleep(3)
        
        print(f"🔍 在 Threads 搜尋: {input_name}")
        
        try:
            search_box = WebDriverWait(driver, 20).until(
                EC.presence_of_element_located((By.XPATH, '//*[@id="barcelona-page-layout"]/div/div/div[2]/div[1]/div[1]/div/div[1]/div/div/div/input'))
            )
            print(f"   ✅ 找到搜尋框")
            
            search_box.clear()
            search_box.send_keys(input_name)
            search_box.send_keys(Keys.RETURN)
            time.sleep(3)
            print(f"   ✅ 成功搜尋: {input_name}")
            
        except Exception as e:
            print(f"   ❌ 搜尋失敗: {e}")
            search_url = f"https://www.threads.net/search?q={input_name}"
            driver.get(search_url)
            time.sleep(3)
            print(f"   ✅ 直接導航到搜尋結果頁面")
            
    except Exception as e:
        print(f"   ❌ 搜尋過程發生錯誤: {e}")
        search_url = f"https://www.threads.net/search?q={input_name}"
        driver.get(search_url)
        time.sleep(3)

def scrape_post_urls_with_time(driver, max_scroll_attempts=50, cutoff_date=None):
    """收集 Threads 貼文URL並同時抓取發布時間 - 速度優化版本"""
    post_data = []
    processed_urls = set()
    
    print(f"🔍 開始收集 Threads 貼文，最多下滑 {max_scroll_attempts} 次")
    
    # 智能停止機制 - 調整為更合理
    no_new_content_count = 0
    max_no_new_content = 3  # 連續15次沒有新內容才停止
    
    # 滾動策略優化 - 平衡速度和覆蓋範圍
    scroll_distances = [2000, 3000, 4000, 5000]  # 適中的滾動距離
    scroll_index = 0
    
    # 記錄最後一次有新內容的滾動次數
    last_new_content_round = 0
    
    for i in range(max_scroll_attempts):
        # 使用不同的滾動距離，增加覆蓋範圍
        scroll_distance = scroll_distances[scroll_index % len(scroll_distances)]
        driver.execute_script(f"window.scrollBy(0, {scroll_distance});")
        
        # 優化等待時間，平衡速度和穩定性
        time.sleep(4)  # 從8秒減少到4秒
        
        # 每15次滾動後，執行激進滾動策略
        if i > 0 and i % 15 == 0:
            print(f"🚀 第 {i+1} 次滾動：執行激進滾動策略...")
            # 快速滾動多次，觸發更多內容載入
            for _ in range(5):  # 從8次減少到5次
                driver.execute_script("window.scrollBy(0, 6000);")
                time.sleep(3)  # 從10秒減少到3秒
            time.sleep(8)  # 從15秒減少到8秒
        
        # 每25次滾動後，滾動到頁面底部再回來
        if i > 0 and i % 25 == 0:
            print(f"🔄 第 {i+1} 次滾動：滾動到頁面底部觸發更多內容...")
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(3)  # 從5秒減少到3秒
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight - 2000);")
            time.sleep(3)  # 從5秒減少到3秒
        
        try:
            js_code = """
            const base = "https://www.threads.net";
            const posts = [];
            const links = document.querySelectorAll('a[href*="/post/"]:not([href*="/media"])');
            
            links.forEach(link => {
                const href = link.getAttribute("href");
                const container = link.closest("article, div");
                let timeInfo = null;
                if (container) {
                    const timeElem = container.querySelector("time");
                    if (timeElem) {
                        timeInfo = timeElem.getAttribute("datetime");
                    }
                }
                posts.push({url: base + href, time: timeInfo});
            });

            const uniquePosts = [];
            const seen = new Set();
            posts.forEach(p => {
                if (!seen.has(p.url)) {
                    seen.add(p.url);
                    uniquePosts.push(p);
                }
            });
            return uniquePosts;
            """
            
            new_posts = driver.execute_script(js_code)
            
            # 檢查是否有新內容
            new_urls_count = 0
            for post in new_posts:
                url = post['url']
                if url in processed_urls:
                    continue
                processed_urls.add(url)
                post_data.append(post)
                new_urls_count += 1
                print(f"✅ 收集到貼文: {url} ({post['time']})")

            # 智能停止檢查 - 更合理的條件
            if new_urls_count == 0:
                no_new_content_count += 1
                print(f"⚠️ 第 {i+1} 次滾動：沒有新內容 (連續 {no_new_content_count}/{max_no_new_content})")
                
                # 如果連續很多次沒有新內容，嘗試更激進的策略
                if no_new_content_count >= 20 and i - last_new_content_round > 40:  # 調整條件
                    print(f"🔄 嘗試更激進的滾動策略...")
                    # 快速滾動多次
                    for _ in range(8):  # 從10次減少到8次
                        driver.execute_script("window.scrollBy(0, 8000);")
                        time.sleep(2)  # 從2秒保持
                    time.sleep(6)  # 從8秒減少到6秒
                    
                    # 檢查是否有新內容
                    new_posts_retry = driver.execute_script(js_code)
                    retry_new_count = 0
                    for post in new_posts_retry:
                        if post['url'] not in processed_urls:
                            processed_urls.add(post['url'])
                            post_data.append(post)
                            retry_new_count += 1
                    
                    if retry_new_count > 0:
                        print(f"🎯 激進策略成功！發現 {retry_new_count} 個新貼文")
                        no_new_content_count = 0
                        last_new_content_round = i
                        new_urls_count = retry_new_count
                
                if no_new_content_count >= max_no_new_content:
                    print(f"🛑 連續 {max_no_new_content} 次滾動沒有新內容，智能停止")
                    break
            else:
                no_new_content_count = 0  # 重置計數器
                last_new_content_round = i  # 記錄最後一次有新內容的滾動
                # 如果有新內容，增加滾動距離
                scroll_index += 1

        except Exception as e:
            print(f"❌ 抓取失敗: {e}")

        print(f"➡️ 第 {i+1} 次滾動後，共收集 {len(post_data)} 貼文 (新內容: {new_urls_count})")
        
        # 如果已經收集到足夠的內容，也可以提前停止
        if len(post_data) >= 3000:  # 從5000減少到3000，平衡數量和速度
            print(f"🛑 已收集到 {len(post_data)} 個貼文，達到上限，停止收集")
            break
        
        # 每80次滾動後，強制刷新頁面
        if i > 0 and i % 80 == 0:
            print(f"🔄 第 {i+1} 次滾動：強制刷新頁面...")
            driver.refresh()
            time.sleep(8)  # 從10秒減少到8秒
            # 重新搜尋 - 需要從外部傳入搜尋關鍵字
            # search_in_threads(driver, search_keyword)  # 這裡需要傳入正確的搜尋關鍵字
            time.sleep(4)  # 從5秒減少到4秒

    print(f"✅ 完成，共收集 {len(post_data)} 個貼文")
    print(f"📊 滾動次數: {i+1}, 智能停止: {'是' if no_new_content_count >= max_no_new_content else '否'}")
    return post_data

def extract_post_id_from_url(url):
    """從 Threads 的 URL 中提取貼文 ID"""
    if not url:
        return None
        
    match1 = re.search(r'/post/([^/?&#]+)', url)
    if match1:
        return match1.group(1)
    
    match2 = re.search(r'/t/([^/?&#]+)', url)
    if match2:
        return match2.group(1)
    
    parts = url.rstrip('/').split('/')
    if parts and parts[-1] and not parts[-1].startswith(('?', '#')):
        if len(parts[-1]) > 5:
            return parts[-1]
    
    return None

def crawl_single_url(driver, url, cookies):
    """爬取單一 Threads 貼文 URL"""
    driver.set_page_load_timeout(30)
    
    # 只在第一次調用時設置 cookies，避免重複設置
    if not hasattr(driver, '_cookies_set'):
        try:
            driver.get("https://www.threads.net")
            time.sleep(2)
            if cookies:
                for cookie in cookies:
                    try:
                        driver.add_cookie(cookie)
                    except:
                        pass
                driver.refresh()
                time.sleep(2)
                driver._cookies_set = True
                print("✅ Cookies 設置完成")
            else:
                print("⚠️ 沒有 cookies 可用")
        except Exception as e:
            print(f"設置 cookies 時出錯: {e}")
    
    retry_count = 0
    max_retries = 3
    
    while retry_count < max_retries:
        try:
            print(f"嘗試載入頁面: {url} (嘗試 {retry_count+1}/{max_retries})")
            driver.get(url)
            
            try:
                WebDriverWait(driver, 30).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, '.x6s0dn4.x78zum5.x1q0g3np'))
                )
            except TimeoutException:
                print("頁面載入超時")
                retry_count += 1
                time.sleep(5)
                continue
            
            time.sleep(random.uniform(3, 5))
            current_scrape_time = datetime.now()
            post_id = extract_post_id_from_url(url)
            
            if not post_id:
                print(f"無法從URL提取貼文ID: {url}")

            try:
                # 抓取用戶名
                unique_users = []
                user_elements = driver.find_elements(By.CSS_SELECTOR, '.x6s0dn4.x78zum5.x1q0g3np')
                for user_element in user_elements:
                    text = user_element.text.replace('\n', '').strip()
                    if text and text != "熱門":
                        unique_users.append(text)
                
                # 抓取內容
                detailed_soup = BeautifulSoup(driver.page_source, 'html.parser')
                spans = detailed_soup.select(
                    'span.x1lliihq.x1plvlek.xryxfnj.x1n2onr6.x193iq5w.xeuugli.x1fj9vlw.x13faqbe.'
                    'x1vvkbs.x1s928wv.xhkezso.x1gmr53x.x1cpjm7i.x1fgarty.x1943h6x.x1i0vuye.'
                    'xjohtrz.xo1l8bm.xp07o12.x1yc453h.xat24cr.xdj266r'
                )
                unique_article = [span.text.strip() for span in spans]
                
                # 抓取按讚數
                soupss = BeautifulSoup(driver.page_source, 'html.parser')
                all_pages = soupss.select('body._ammd._aqff.system-fonts--body.segoe')
                all_pages_combined = ' '.join([page.text for page in all_pages])
                likes = re.findall(r'讚(\d+)', all_pages_combined)
                if likes:
                    likes = likes[1:]
                likes = [int(like) for like in likes]
                
                if not unique_users or not unique_article:
                    print(f"未能獲取到足夠的數據, 用戶: {len(unique_users)}, 文章: {len(unique_article)}")
                    driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                    time.sleep(2)
                    driver.execute_script("window.scrollTo(0, 0);")
                    time.sleep(2)
                    
                    user_elements = driver.find_elements(By.CSS_SELECTOR, '.x6s0dn4.x78zum5.x1q0g3np')
                    unique_users = []
                    for user_element in user_elements:
                        text = user_element.text.replace('\n', '').strip()
                        if text and text != "熱門":
                            unique_users.append(text)
                    
                    detailed_soup = BeautifulSoup(driver.page_source, 'html.parser')
                    spans = detailed_soup.select(
                        'span.x1lliihq.x1plvlek.xryxfnj.x1n2onr6.x193iq5w.xeuugli.x1fj9vlw.x13faqbe.'
                        'x1vvkbs.x1s928wv.xhkezso.x1gmr53x.x1cpjm7i.x1fgarty.x1943h6x.x1i0vuye.'
                        'xjohtrz.xo1l8bm.xp07o12.x1yc453h.xat24cr.xdj266r'
                    )
                    unique_article = [span.text.strip() for span in spans]
                
                final_likes = [likes[i] if i < len(likes) else 0 for i in range(len(unique_article))]
                user_comments = [comment.replace('\xa0', ' ').replace('\n', ' ').replace('翻譯', '') for comment in unique_article]

                for i in range(len(user_comments)):
                    if i >= len(unique_users):
                        unique_users.append('')

                main_post_time_str = current_scrape_time.strftime("%Y-%m-%d")
                
                replies_with_ids = []
                for i in range(len(user_comments) - 1):
                    reply_id = None
                    if post_id and unique_users[i+1]:
                        reply_id = f"{post_id}-{unique_users[i+1]}-{current_scrape_time.strftime('%Y%m%d%H%M%S')}"
                    
                    replies_with_ids.append({
                        "threads_comment_id": reply_id,
                        "用戶": unique_users[i+1] if i + 1 < len(unique_users) else '',
                        "留言": user_comments[i+1],
                        "按讚數": final_likes[i+1] if i + 1 < len(final_likes) else 0,
                        "時間": main_post_time_str
                    })

                post_data = {
                    "source": "threads",
                    "threads_post_id": post_id,
                    "threads_post_url": url,
                    "主貼文": {
                        "用戶": unique_users[0] if unique_users else '',
                        "時間": main_post_time_str,
                        "相對時間": "now",
                        "內容": user_comments[0] if user_comments else ''
                    },
                    "回覆": replies_with_ids,
                    "抓取時間": current_scrape_time.strftime("%Y-%m-%d %H:%M:%S")
                }
                
                is_main_post_empty = not any(post_data["主貼文"].values())
                
                if not is_main_post_empty:
                    return post_data, None
                else:
                    print(f"主貼文內容為空，可能未能正確抓取: {url}")
                    retry_count += 1
                    
            except Exception as e:
                print(f"處理頁面數據時出錯: {e}")
                retry_count += 1
                time.sleep(3)
                
        except Exception as e:
            print(f"爬取URL時發生未預期錯誤: {e}")
            retry_count += 1
            time.sleep(3)
    
    return None, f"重試{max_retries}次後仍然失敗"

def crawl_worker(url_queue, cookies, headless, result_list, lock, failed_log_path, name, last_crawled_time, worker_id, webdriver_pool):
    """Threads爬蟲工作執行緒 - 修復版本，使用WebDriver池"""
    print(f"🧵 Threads爬蟲工作執行緒 {worker_id} 開始工作")
    
    try:
        while True:
            try:
                url = url_queue.get(timeout=10)
            except queue.Empty:
                print(f"🧵 Threads爬蟲工作執行緒 {worker_id} 佇列為空，退出")
                break
            if url is None:
                url_queue.task_done()
                print(f"🧵 Threads爬蟲工作執行緒 {worker_id} 收到退出信號")
                break
            
            # 🔥 修復：使用WebDriver池
            if webdriver_pool is not None:
                try:
                    with webdriver_pool.get_driver(thread_id=worker_id, headless=headless) as driver:
                        print(f"🧵 Threads爬蟲工作執行緒 {worker_id} 從pool取得driver")
                        
                        try:
                            print(f"🧵 Threads爬蟲工作執行緒 {worker_id} 處理URL: {url}")
                            post_data, error = crawl_single_url(driver, url, cookies)
                            
                            if post_data:
                                should_add = True
                                if last_crawled_time:
                                    main_post_time_str = post_data.get("主貼文", {}).get("時間", "")
                                    try:
                                        # 🔥 修復：改善日期解析邏輯
                                        if main_post_time_str and isinstance(main_post_time_str, str):
                                            main_post_time = datetime.strptime(main_post_time_str, '%Y-%m-%d')
                                            if main_post_time <= last_crawled_time:
                                                print(f"⏭️ 跳過舊貼文: {url}, 日期為 {main_post_time.strftime('%Y-%m-%d')}")
                                                should_add = False
                                            else:
                                                print(f"✅ 處理新貼文: {url}, 日期為 {main_post_time.strftime('%Y-%m-%d')}")
                                        else:
                                            print(f"⚠️ 貼文時間格式異常: {main_post_time_str}")
                                    except (ValueError, TypeError, AttributeError) as e:
                                        print(f"⚠️ 解析貼文日期時出錯: {main_post_time_str}, 錯誤: {e}")
                                        # 日期解析失敗時，預設添加貼文
                                        should_add = True
                                
                                if should_add:
                                    with lock:
                                        post_id = post_data.get("threads_post_id")
                                        # 🔥 修復：改善重複檢查邏輯
                                        if post_id:
                                            existing_post = next((p for p in result_list if p.get("threads_post_id") == post_id), None)
                                            
                                            if existing_post:
                                                existing_post.update(post_data)
                                                print(f"🔄 更新貼文: {url}")
                                            else:
                                                result_list.append(post_data)
                                                print(f"➕ 添加新貼文: {url}")
                                        else:
                                            # 沒有ID時直接添加
                                            result_list.append(post_data)
                                            print(f"➕ 添加無ID貼文: {url}")
                            else:
                                print(f"❌ Threads爬蟲工作執行緒 {worker_id}: {url} 失敗，原因: {error}")
                                if failed_log_path is not None and name is not None:
                                    with lock:
                                        record_failed_url(failed_log_path, name, url, error)
                                        
                        except Exception as e:
                            print(f"❌ Threads爬蟲工作執行緒 {worker_id} 處理URL時發生錯誤: {e}")
                            import traceback
                            traceback.print_exc()
                        
                        url_queue.task_done()
                        
                except Exception as e:
                    print(f"❌ Threads爬蟲工作執行緒 {worker_id} 獲取WebDriver失敗: {e}")
                    url_queue.task_done()
                    continue
            else:
                print(f"⚠️ Threads爬蟲工作執行緒 {worker_id} 警告：未使用 WebDriver 池")
                url_queue.task_done()
                continue
                
    except Exception as e:
        print(f"❌ Threads爬蟲工作執行緒 {worker_id} 發生未預期錯誤: {e}")
        import traceback
        traceback.print_exc()
    finally:
        print(f"🧵 Threads爬蟲工作執行緒 {worker_id} 結束工作")

def record_failed_url(log_path, name, url, error):
    """記錄失敗的URL到日誌文件"""
    try:
        if os.path.exists(log_path):
            with open(log_path, 'r', encoding='utf-8') as f:
                try:
                    failed_data = json.load(f)
                except Exception:
                    failed_data = {}
        else:
            failed_data = {}
        
        if name not in failed_data:
            failed_data[name] = []
        
        failed_data[name].append({
            "url": url,
            "error": str(error),
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        })
        
        with open(log_path, 'w', encoding='utf-8') as f:
            json.dump(failed_data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"記錄失敗URL時出錯: {e}")

def multi_thread_crawl_posts(post_urls, cookies, output_path, headless=False, num_threads=1, name=None, 
                       last_crawled_time=None, processed_post_ids=None, webdriver_pool=None):
    """多執行緒爬取貼文，支援WebDriverPool - 修復版本"""
    start_time = time.time()
    print(f"🚀 開始多執行緒爬取，使用 {num_threads} 個執行緒，headless={headless}")
    
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    results = []
    if os.path.exists(output_path):
        try:
            with open(output_path, 'r', encoding='utf-8') as f:
                results = json.load(f)
            print(f"✅ 已載入 {len(results)} 筆現有資料")
        except Exception as e:
            print(f"⚠️ 載入現有資料時出錯: {e}")
    
    if not post_urls:
        print("⚠️ 沒有URL需要處理")
        return results
    
    print(f"📊 共有 {len(post_urls)} 個URL需要處理")
    
    lock = threading.Lock()
    url_queue = queue.Queue()
    
    for url in post_urls:
        url_queue.put(url)
    
    for _ in range(num_threads):
        url_queue.put(None)
    
    failed_log_path = os.path.join(os.path.dirname(output_path), 'failed.json')
    threads = []
    
    # 🔥 修復：確保WebDriver池存在
    if webdriver_pool is None:
        print("⚠️ 未提供WebDriver池，創建新的池")
        webdriver_pool = WebDriverPool(max_instances=num_threads, headless=headless)
        should_close_pool = True
    else:
        should_close_pool = False
    
    try:
        for i in range(num_threads):
            worker_id = i + 1
            t = threading.Thread(
                target=crawl_worker, 
                args=(url_queue, cookies, headless, results, lock, failed_log_path, name, last_crawled_time, worker_id, webdriver_pool), 
                daemon=True,
            )
            threads.append(t)
            t.start()
            time.sleep(1)  # 減少啟動間隔
        
        # 等待所有執行緒完成
        for t in threads:
            try:
                t.join(timeout=300)  # 增加超時時間到5分鐘
            except Exception as e:
                print(f"⚠️ 執行緒等待超時: {e}")
        
        # 保存結果
        try:
            with lock:
                with open(output_path, 'w', encoding='utf-8') as f:
                    json.dump(results, f, ensure_ascii=False, indent=2)
                print(f"💾 已儲存最終結果，共 {len(results)} 筆資料")
        except Exception as e:
            print(f"❌ 儲存最終結果時出錯: {e}")
        
    finally:
        # 確保WebDriver池被正確關閉
        if should_close_pool and webdriver_pool:
            try:
                webdriver_pool.close_all()
                print("🧹 已關閉臨時創建的WebDriver池")
            except Exception as e:
                print(f"⚠️ 關閉WebDriver池時出錯: {e}")
    
    total_time = time.time() - start_time
    print(f"🎉 多執行緒爬取完成! 共處理 {len(post_urls)} 個URL，耗時 {total_time:.1f} 秒")
    
    return results

def crawl_threads_all_in_one(name, output_dir=None, headless=True, num_threads=4, last_crawled_time=None, ext_driver=None, ext_cookies=None):
    """
    Threads 爬蟲主函數 - 修復版本，使用WebDriver池管理
    
    參數:
        name: 立委姓名
        output_dir: 輸出目錄
        headless: 是否使用無頭模式
        num_threads: 執行緒數量
        last_crawled_time: 上次爬取時間
        ext_driver: 外部WebDriver（已棄用，改為使用WebDriver池）
        ext_cookies: 外部cookies
        
    返回:
        dict: 爬取結果
    """
    # 設定輸出目錄
    if output_dir is None:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        href_dir = os.path.join(current_dir, 'href', 'threads')
        data_dir = os.path.join(current_dir, 'data', 'threads')
    else:
        href_dir = os.path.join(output_dir, 'href', 'threads')
        data_dir = os.path.join(output_dir, 'data', 'threads')
    
    os.makedirs(href_dir, exist_ok=True)
    os.makedirs(data_dir, exist_ok=True)
    
    print(f"🧵 Threads URL收集: {name}")
    print(f"📁 使用路徑: href_dir={href_dir}, data_dir={data_dir}")

    # 🔥 修復：使用WebDriver池而不是單個WebDriver
    webdriver_pool = None
    cookies = None

    try:
        # 步驟1: 建立WebDriver池並登入
        if ext_cookies is None:
            print("🔐 使用帳號 a102358575@gmail.com 登入 Threads...")
            # 創建臨時WebDriver進行登入
            temp_driver = initialize_driver(headless=headless, thread_id=1)
            try:
                cookies = login_to_threads(temp_driver, "a102358575@gmail.com", "A1B2C3D4E5F6G7H8I9")
            finally:
                temp_driver.quit()
        else:
            cookies = ext_cookies
            print("✅ 使用外部 cookies")

        # 步驟2: 搜尋並收集URL（單執行緒）
        print(f"🔍 單執行緒搜尋關鍵字: {name}")
        
        # 使用WebDriver池進行搜尋
        webdriver_pool = WebDriverPool(max_instances=1, headless=headless)
        with webdriver_pool.get_driver() as driver:
            search_in_threads(driver, name)
            # 收集URL
            post_urls = scrape_post_urls_with_time(driver, max_scroll_attempts=100, cutoff_date=last_crawled_time)

        # 保存URL
        href_file_path = os.path.join(href_dir, f"{name}.json")
        with open(href_file_path, 'w', encoding='utf-8') as f:
            json.dump(post_urls, f, ensure_ascii=False, indent=2)

        print(f"✅ Threads URL收集完成: {name}, 收集到 {len(post_urls)} 个URL")

        # 如果沒有URL，直接返回
        if not post_urls:
            return {
                'name': name,
                'platform': 'threads',
                'url_count': 0,
                'video_count': 0,
                'status': 'no_urls_found'
            }

        # 步驟3: 使用多執行緒抓取內容
        print(f"🚀 開始多執行緒抓取 {len(post_urls)} 個貼文內容...")

        # 從post_urls中提取URL列表
        url_list = []
        for post_data in post_urls:
            if isinstance(post_data, dict) and 'url' in post_data:
                url_list.append(post_data['url'])
                print(f"✅ 提取URL: {post_data['url']} (時間: {post_data.get('time', 'N/A')})")
            elif isinstance(post_data, str):
                url_list.append(post_data)
                print(f"✅ 提取URL: {post_data}")

        print(f"提取到 {len(url_list)} 個有效URL")

        # 🔥 修復：使用WebDriver池進行多執行緒抓取
        if webdriver_pool:
            webdriver_pool.close_all()
        
        # 創建新的WebDriver池用於內容抓取
        content_webdriver_pool = WebDriverPool(max_instances=num_threads, headless=headless)
        
        try:
            result = multi_thread_crawl_posts(
                url_list,
                cookies,
                os.path.join(data_dir, f"{name}.json"),
                headless=headless,
                num_threads=num_threads,
                name=name,
                last_crawled_time=last_crawled_time,
                webdriver_pool=content_webdriver_pool
            )
        finally:
            content_webdriver_pool.close_all()

        # 🔥 修復：統計結果的邏輯錯誤
        video_count = 0
        data_file_path = os.path.join(data_dir, f"{name}.json")
        if os.path.exists(data_file_path):
            try:
                with open(data_file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    # 修復：確保data是列表類型
                    if isinstance(data, list):
                        video_count = len(data)
                    else:
                        video_count = 0
                        print(f"⚠️ 數據格式異常，預期列表但得到: {type(data)}")
            except Exception as e:
                print(f"⚠️ 讀取數據檔案失敗: {e}")
                video_count = 0

        return {
            'name': name,
            'platform': 'threads',
            'url_count': len(post_urls),
            'video_count': video_count,
            'status': 'success',
            'result': result
        }

    except Exception as e:
        print(f"❌ Threads爬取失敗: {e}")
        import traceback
        traceback.print_exc()
        
        return {
            'name': name,
            'platform': 'threads',
            'url_count': 0,
            'video_count': 0,
            'status': 'error',
            'error': str(e)
        }
    
    finally:
        # 確保WebDriver池被正確關閉
        if webdriver_pool:
            try:
                webdriver_pool.close_all()
            except Exception as e:
                print(f"⚠️ 關閉WebDriver池時出錯: {e}")

def crawl_multiple_legislators_threads(legislator_names, output_dir, headless=True, num_threads=4, last_crawled_time=None):
    """
    爬取多個立委的 Threads 資料 - 修復版本，使用WebDriver池
    
    採用兩階段策略：
    1. 單執行緒收集每個立委的 URL
    2. 多執行緒爬取內容
    
    參數:
        legislator_names: 立委名稱列表
        output_dir: 輸出目錄
        headless: 是否使用無頭模式
        num_threads: 內容爬取時的執行緒數量
        last_crawled_time: 上次爬取時間
        
    返回:
        dict: 爬取結果統計
    """
    print(f"🚀 開始爬取 {len(legislator_names)} 個立委的 Threads 資料")
    print(f"📋 立委列表: {', '.join(legislator_names)}")
    print(f"🔧 配置: headless={headless}, 內容爬取執行緒數={num_threads}")
    
    results = {}
    total_urls = 0
    total_posts = 0
    
    try:
        # 階段1: 單執行緒收集所有立委的 URL
        print("\n" + "="*60)
        print("🔍 階段1: 單執行緒收集所有立委的 URL")
        print("="*60)
        
        all_urls = {}  # 儲存每個立委的 URL 列表
        
        for i, name in enumerate(legislator_names, 1):
            print(f"\n📊 處理第 {i}/{len(legislator_names)} 個立委: {name}")
            
            try:
                # 單執行緒收集 URL
                result = crawl_threads_all_in_one(
                    name=name,
                    output_dir=output_dir,
                    headless=headless,
                    num_threads=1,  # URL 收集階段只用 1 個執行緒
                    last_crawled_time=last_crawled_time
                )
                
                # 🔥 修復：改善結果處理邏輯
                if isinstance(result, dict) and result.get('status') == 'success':
                    url_count = result.get('url_count', 0)
                    all_urls[name] = url_count
                    total_urls += url_count
                    print(f"✅ {name}: 成功收集 {url_count} 個 URL")
                else:
                    print(f"❌ {name}: URL 收集失敗")
                    all_urls[name] = 0
                    
            except Exception as e:
                print(f"❌ {name}: 處理過程中發生錯誤: {e}")
                all_urls[name] = 0
        
        print(f"\n📊 URL 收集階段完成，總計收集到 {total_urls} 個 URL")
        
        # 階段2: 多執行緒爬取內容
        if total_urls > 0:
            print("\n" + "="*60)
            print("🚀 階段2: 多執行緒爬取內容")
            print("="*60)
            
            # 🔥 修復：創建 WebDriver 池用於內容爬取
            webdriver_pool = WebDriverPool(max_instances=num_threads, headless=headless)
            
            try:
                for i, name in enumerate(legislator_names, 1):
                    if all_urls[name] > 0:  # 只處理有 URL 的立委
                        print(f"\n📊 處理第 {i}/{len(legislator_names)} 個立委的內容: {name}")
                        
                        try:
                            # 多執行緒爬取內容
                            result = crawl_threads_all_in_one(
                                name=name,
                                output_dir=output_dir,
                                headless=headless,
                                num_threads=num_threads,  # 內容爬取使用多執行緒
                                last_crawled_time=last_crawled_time
                            )
                            
                            # 🔥 修復：改善結果處理邏輯
                            if isinstance(result, dict) and result.get('status') == 'success':
                                url_count = result.get('url_count', 0)
                                post_count = result.get('video_count', 0)
                                results[name] = {
                                    'url_count': url_count,
                                    'post_count': post_count,
                                    'status': 'success'
                                }
                                total_posts += post_count
                                print(f"✅ {name}: 成功爬取 {post_count} 個貼文")
                            else:
                                error_msg = result.get('error', '未知錯誤') if isinstance(result, dict) else str(result)
                                results[name] = {
                                    'url_count': all_urls[name],
                                    'post_count': 0,
                                    'status': 'content_crawl_failed',
                                    'error': error_msg
                                }
                                print(f"❌ {name}: 內容爬取失敗 - {error_msg}")
                        except Exception as e:
                            print(f"❌ {name}: 內容爬取過程中發生錯誤: {e}")
                            results[name] = {
                                'url_count': all_urls[name],
                                'post_count': 0,
                                'status': 'content_crawl_error',
                                'error': str(e)
                            }
                    else:
                        print(f"⏭️ {name}: 沒有URL，跳過內容爬取")
                        results[name] = {
                            'url_count': 0,
                            'post_count': 0,
                            'status': 'no_urls'
                        }
            finally:
                # 確保WebDriver池被正確關閉
                try:
                    webdriver_pool.close_all()
                    print("🧹 WebDriver池已關閉")
                except Exception as e:
                    print(f"⚠️ 關閉WebDriver池時出錯: {e}")
        else:
            print("⚠️ 沒有收集到任何URL，跳過內容爬取階段")
            for name in legislator_names:
                results[name] = {
                    'url_count': 0,
                    'post_count': 0,
                    'status': 'no_urls_collected'
                }
        
        # 輸出最終統計
        print("\n" + "="*60)
        print("📊 最終統計結果")
        print("="*60)
        print(f"總立委數: {len(legislator_names)}")
        print(f"總URL數: {total_urls}")
        print(f"總貼文數: {total_posts}")
        
        success_count = sum(1 for r in results.values() if r.get('status') == 'success')
        print(f"成功處理: {success_count}/{len(legislator_names)} 位立委")
        
        return results
        
    except Exception as e:
        print(f"❌ 多立委爬取過程中發生錯誤: {e}")
        import traceback
        traceback.print_exc()
        
        # 返回部分結果
        for name in legislator_names:
            if name not in results:
                results[name] = {
                    'url_count': 0,
                    'post_count': 0,
                    'status': 'error',
                    'error': str(e)
                }
        
        return results
