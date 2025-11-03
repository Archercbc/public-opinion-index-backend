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
    try:
        from .webdriver_pool import WebDriverPool
    except ImportError:
        from webdriver_pool import WebDriverPool
except ImportError:
    from webdriver_pool import WebDriverPool

THREADS_EMAIL = os.environ.get('THREADS_EMAIL')
THREADS_PASSWORD = os.environ.get('THREADS_PASSWORD')

def parse_threads_time(time_str):
    """解析 Threads 時間格式，支援兩種格式：
    1. 相對時間：<span>2小時</span><span>1天</span>
    2. 絕對時間：<time datetime="2025-10-17T02:45:01.000Z">
    """
    from datetime import datetime, timedelta, date
    
    if not time_str:
        return None
    
    try:
        # 格式1: 絕對時間 datetime="2025-10-17T02:45:01.000Z"
        if 'T' in time_str and 'Z' in time_str:
            post_time = datetime.fromisoformat(time_str.replace('Z', '+00:00'))
            return post_time.date()
        
        # 格式2: 相對時間 <span>2小時</span><span>1天</span>
        # 使用正則表達式提取數字和單位
        import re
        
        # 匹配模式：數字+單位（小時、天、分鐘等）
        patterns = [
            (r'(\d+)\s*小時', 'hours'),
            (r'(\d+)\s*天', 'days'), 
            (r'(\d+)\s*分鐘', 'minutes'),
            (r'(\d+)\s*秒', 'seconds'),
            (r'(\d+)\s*小時前', 'hours'),
            (r'(\d+)\s*天前', 'days'),
            (r'(\d+)\s*分鐘前', 'minutes'),
            (r'(\d+)\s*秒前', 'seconds')
        ]
        
        # 計算總的時間差
        total_hours = 0
        total_days = 0
        
        for pattern, unit in patterns:
            matches = re.findall(pattern, time_str)
            for match in matches:
                value = int(match)
                if unit == 'hours':
                    total_hours += value
                elif unit == 'days':
                    total_days += value
                elif unit == 'minutes':
                    total_hours += value / 60
                elif unit == 'seconds':
                    total_hours += value / 3600
        
        # 計算實際日期
        if total_hours > 0 or total_days > 0:
            now = datetime.now()
            time_diff = timedelta(days=total_days, hours=total_hours)
            post_time = now - time_diff
            return post_time.date()
        
        return None
        
    except Exception as e:
        print(f"⚠️ 時間解析失敗: {time_str}, 錯誤: {e}")
        return None

def initialize_driver(headless=False, thread_id=None, retries=3):
    """初始化 Chrome WebDriver - 優化反偵測設定"""
    for attempt in range(retries):
        temp_dir = None
        try:
            temp_dir = tempfile.mkdtemp(prefix=f"threads_crawler_{thread_id or 'main'}_")
            
            options = Options()
            # 🔥 Threads 爬蟲支持 headless 模式，但增加反偵測措施
            if headless:
                print("🔒 使用 headless 模式，增加反偵測措施")
                #options.add_argument("--headless=new")  # 使用傳統 headless 模式，更穩定
                #options.add_argument("--disable-gpu")  # headless 模式下需要
                #options.add_argument("--no-sandbox")   # headless 模式下需要
                #options.add_argument("--disable-dev-shm-usage")  # headless 模式下需要
                #options.add_argument("--disable-web-security")  # headless 模式下需要
                #options.add_argument("--allow-running-insecure-content")  # headless 模式下需要
            else:
                print("🖥️ 使用有界面模式，模擬真實瀏覽器")
            
            # 🔥 核心反偵測選項 - 模擬真實瀏覽器
            options.add_argument("--disable-blink-features=AutomationControlled")
            options.add_experimental_option("excludeSwitches", ["enable-automation"])
            options.add_experimental_option('useAutomationExtension', False)
            options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
            options.add_experimental_option('useAutomationExtension', False)
            
            # 🔇 關閉所有日誌訊息
            options.add_argument("--log-level=3")  # 只顯示致命錯誤
            options.add_argument("--silent")
            options.add_argument("--disable-logging")
            options.add_experimental_option('excludeSwitches', ['enable-logging'])
            
            # 🔇 關閉 DevTools 訊息
            options.add_argument("--disable-dev-tools")
            options.add_argument("--disable-extensions")
            
            # 🔇 關閉 GPU 相關錯誤
            options.add_argument("--disable-software-rasterizer")
            options.add_argument("--disable-webgl")
            options.add_argument("--disable-webgl2")
            options.add_argument("--enable-unsafe-swiftshader")  # 關鍵：解決 WebGL 錯誤
            # 音頻靜音設定
            options.add_argument("--mute-audio")
            options.add_argument("--disable-audio")
            options.add_argument("--disable-audio-output")
            options.add_argument("--disable-sound")
            options.add_argument("--autoplay-policy=no-user-gesture-required")
            
            # 🔥 基本穩定性選項
            options.add_argument('--no-sandbox')
            options.add_argument("--disable-dev-shm-usage")
            options.add_argument("--disable-gpu")
            
            # 🔥 模擬真實瀏覽器行為
            options.add_argument("--start-maximized")  # 最大化視窗
            options.add_argument("--disable-infobars")  # 移除資訊列
            options.add_argument("--disable-extensions")  # 移除擴充功能
            
            # 🔥 記憶體優化 - 減少記憶體使用，避免網路問題
            options.add_argument("--memory-pressure-off")
            options.add_argument("--max_old_space_size=2048")  # 減少到2GB，與YouTube爬蟲一致
            options.add_argument("--js-flags=--max-old-space-size=2048")
            
            # 🔥 簡化配置 - 移除可能導致網路問題的設置
            # 不再為每個執行緒分配獨立端口和目錄，減少資源消耗
            if not headless:  # 只在非headless模式下使用這些設置
                options.add_argument(f"--user-data-dir={temp_dir}")
            
            # 🔥 真實的用戶代理 - 使用最新的 Chrome 版本
            user_agents = [
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"
            ]
            selected_ua = random.choice(user_agents)
            options.add_argument(f"user-agent={selected_ua}")
            
            # 🔥 視窗設置 - 模擬真實瀏覽器
            options.add_argument("--window-size=1920,1080")
            
            service = Service(ChromeDriverManager().install())
            service.start()
            
            driver = webdriver.Chrome(service=service, options=options)
            driver._temp_dir = temp_dir
            
            # 🔥 簡化反偵測腳本 - 只保留必要的，避免過度複雜化
            driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            
            # 🔥 設定合理的超時時間
            driver.set_page_load_timeout(30)
            driver.implicitly_wait(10)
            
            # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
            try:
                print(f"✅ 成功建立Threads爬蟲Chrome瀏覽器驅動 (執行緒ID: {thread_id or 'main'})")
            except (ValueError, OSError):
                pass  # 忽略 I/O 錯誤
            return driver
            
        except Exception as e:
            # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
            try:
                print(f"建立瀏覽器驅動失敗 (嘗試 {attempt + 1}/{retries}): {e}")
            except (ValueError, OSError):
                pass  # 忽略 I/O 錯誤
            if temp_dir and os.path.exists(temp_dir):
                try:
                    shutil.rmtree(temp_dir, ignore_errors=True)
                except:
                    pass
            if attempt == retries - 1:
                raise
            time.sleep(3)  # 增加等待時間

def login_to_threads(driver, username, password):
    """登入 Threads 平台 - 優化版本，增加人類化行為"""
    # 🔥 使用更自然的視窗大小
    driver.set_window_size(1920, 1080)
    
    login_url = "https://www.threads.net/login/?hl=zh-tw"
    driver.get(login_url)
    
    try:
        # 🔥 等待頁面完全載入
        time.sleep(random.uniform(3, 5))
        
        # 等待用戶名輸入框出現
        username_input = WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "input[autocomplete='username']"))
        )
        
        # 🔥 人類化的用戶名輸入 - 模擬真實打字
        print("🔐 開始輸入用戶名...")
        for char in username:
            username_input.send_keys(char)
            time.sleep(random.uniform(0.05, 0.15))  # 模擬真實打字速度
        
        time.sleep(random.uniform(0.5, 1.5))  # 輸入完成後的停頓
        
        # 等待密碼輸入框出現
        password_input = WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='password']"))
        )
        
        # 🔥 人類化的密碼輸入
        print("🔐 開始輸入密碼...")
        for char in password:
            password_input.send_keys(char)
            time.sleep(random.uniform(0.05, 0.15))  # 模擬真實打字速度
        
        time.sleep(random.uniform(0.8, 2.0))  # 輸入完成後的停頓
        
        # 🔥 模擬人類點擊登入按鈕
        print("🔐 點擊登入按鈕...")
        password_input.send_keys(Keys.RETURN)
        
        # 🔥 等待登入過程完成
        print("⏳ 等待登入完成...")
        time.sleep(10)
        time.sleep(random.uniform(12, 18))  # 隨機等待時間
        time.sleep(10)
        # 獲取並返回 cookies
        cookies = driver.get_cookies()
        print(f"✅ 成功獲取 {len(cookies)} 個 cookies")
        
        # 🔥 登入成功後的額外等待，讓頁面完全載入
        time.sleep(random.uniform(3, 6))
        
        return cookies
        
    except Exception as e:
        print(f"❌ 登入過程中出現問題: {e}")
        return []

def search_in_threads(driver, input_name):
    """在 Threads 中搜尋關鍵字並點擊「最近」按鈕"""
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
            time.sleep(10)
            print(f"   ✅ 直接導航到搜尋結果頁面")
        
        # 點擊「最近」按鈕 - 使用多種選擇器嘗試
        try:
            print("🕒 點擊「最近」按鈕以獲取最新內容...")
            
            # 嘗試多種選擇器 - 優化版本
            selectors = [
                # 最新的 Threads 界面選擇器
                'a[href*="sort=recent"]',
                'a[aria-label="最近"]',
                'button[aria-label="最近"]',
                'div[role="tab"] a[aria-label="最近"]',
                'div[role="tablist"] a[aria-label="最近"]',
                # 通用文字選擇器
                '//a[contains(text(), "最近")]',
                '//button[contains(text(), "最近")]',
                '//div[contains(text(), "最近")]',
                # 舊版選擇器
                '//*[@id="barcelona-page-layout"]/div/div/div[2]/div[1]/div[1]/div/div[1]/div[2]/a',
                'a[aria-current="page"][aria-label="最近"]',
                'div[role="tab"]:contains("最近")',
                'a:contains("最近")'
            ]
            
            recent_button = None
            for i, selector in enumerate(selectors):
                try:
                    print(f"   🔍 嘗試選擇器 {i+1}/{len(selectors)}: {selector}")
                    
                    if selector.startswith('//'):
                        # XPath 選擇器
                        recent_button = WebDriverWait(driver, 5).until(
                            EC.element_to_be_clickable((By.XPATH, selector))
                        )
                    elif ':contains(' in selector:
                        # 使用 XPath 處理包含文字的選擇器
                        xpath = f"//a[contains(text(), '最近')]"
                        recent_button = WebDriverWait(driver, 5).until(
                            EC.element_to_be_clickable((By.XPATH, xpath))
                        )
                    else:
                        # CSS 選擇器
                        recent_button = WebDriverWait(driver, 5).until(
                            EC.element_to_be_clickable((By.CSS_SELECTOR, selector))
                        )
                    
                    print(f"   ✅ 使用選擇器找到按鈕: {selector}")
                    break
                    
                except Exception as e:
                    print(f"   ⚠️ 選擇器失敗: {selector} - {str(e)[:50]}...")
                    continue
            
            if recent_button:
                # 使用 JavaScript 點擊，更穩定
                driver.execute_script("arguments[0].click();", recent_button)
                time.sleep(3)
                print("   ✅ 成功點擊「最近」按鈕")
            else:
                raise Exception("找不到「最近」按鈕")
                
        except Exception as e:
            print(f"   ⚠️ 無法點擊「最近」按鈕: {e}")
            
    except Exception as e:
        print(f"   ❌ 搜尋過程發生錯誤: {e}")
        search_url = f"https://www.threads.net/search?q={input_name}"
        driver.get(search_url)
        time.sleep(3)

def scrape_post_urls_with_time(driver, max_scroll_attempts=30, cutoff_date=None):
    """收集 Threads 貼文URL並同時抓取發布時間 - 帶日期檢查的版本"""
    import time
    from datetime import datetime, timedelta, date
    
    post_data = []
    processed_urls = set()
    start_time = time.time()
    max_duration = 2 * 60 * 60  # 最多兩小時（秒）
    
    # 轉換 cutoff_date 為 date 對象
    if cutoff_date:
        if isinstance(cutoff_date, str):
            cutoff_date = datetime.fromisoformat(cutoff_date).date()
        elif isinstance(cutoff_date, datetime):
            cutoff_date = cutoff_date.date()
        elif not isinstance(cutoff_date, date):
            print(f"⚠️ 無效的 cutoff_date 類型: {type(cutoff_date)}")
            cutoff_date = None
    
    print(f"🔍 開始收集 Threads 貼文，最多下滑 {max_scroll_attempts} 次，最多抓取 {max_duration//3600} 小時")
    if cutoff_date:
        print(f"📅 日期過濾：只收集 {cutoff_date} 之後的貼文")
    
    # 智能停止機制 - 調整為更寬鬆，收集更多URL
    no_new_content_count = 0
    max_no_new_content = 10  # 連續10次沒有新內容才停止
    
    # 日期檢查機制
    consecutive_old_posts = 0  # 連續超出日期的貼文數量
    max_consecutive_old_posts = 3  # 連續3次超出日期就停止
    
    # 滾動策略優化 - 平衡速度和覆蓋範圍
    scroll_distances = [2000, 3000, 4000, 5000]  # 適中的滾動距離
    scroll_index = 0
    
    # 記錄最後一次有新內容的滾動次數
    last_new_content_round = 0
    
    for i in range(max_scroll_attempts):
        # 檢查是否超過最大時間限制
        elapsed_time = time.time() - start_time
        if elapsed_time >= max_duration:
            print(f"⏰ 已達到最大時間限制 ({max_duration//3600} 小時)，停止收集")
            break
            
        # 每10次滾動顯示進度
        if i % 10 == 0:
            elapsed_minutes = int(elapsed_time // 60)
            print(f"📊 進度: 第 {i+1} 次滾動，已用時 {elapsed_minutes} 分鐘，收集到 {len(post_data)} 個貼文")
        
        # 使用不同的滾動距離，增加覆蓋範圍
        scroll_distance = scroll_distances[scroll_index % len(scroll_distances)]
        driver.execute_script(f"window.scrollBy(0, {scroll_distance});")
        
        # 優化等待時間，平衡速度和穩定性
        time.sleep(2)  # 從4秒減少到2秒
        
        # 每10次滾動後，執行激進滾動策略
        if i > 0 and i % 10 == 0:
            print(f"🚀 第 {i+1} 次滾動：執行激進滾動策略...")
            # 快速滾動多次，觸發更多內容載入
            for _ in range(3):  # 從5次減少到3次
                driver.execute_script("window.scrollBy(0, 6000);")
                time.sleep(1)  # 從3秒減少到1秒
            time.sleep(3)  # 從8秒減少到3秒
        
        # 每15次滾動後，滾動到頁面底部再回來
        if i > 0 and i % 15 == 0:
            print(f"🔄 第 {i+1} 次滾動：滾動到頁面底部觸發更多內容...")
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(2)  # 從3秒減少到2秒
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight - 2000);")
            time.sleep(2)  # 從3秒減少到2秒
        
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
                    // 優先查找 datetime 格式的時間
                    const timeElem = container.querySelector("time");
                    if (timeElem) {
                        timeInfo = timeElem.getAttribute("datetime");
                    } else {
                        // 如果沒有 datetime，查找相對時間格式
                        const timeSpans = container.querySelectorAll("span");
                        let relativeTime = "";
                        timeSpans.forEach(span => {
                            const text = span.textContent || span.innerText || "";
                            if (text.match(/\\d+\\s*(小時|天|分鐘|秒)/)) {
                                relativeTime += text + " ";
                            }
                        });
                        if (relativeTime.trim()) {
                            timeInfo = relativeTime.trim();
                        }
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
            
            # 檢查是否有新內容並進行日期過濾
            new_urls_count = 0
            old_posts_in_this_round = 0  # 這一輪中超出日期的貼文數量
            
            for post in new_posts:
                url = post['url']
                if url in processed_urls:
                    continue
                processed_urls.add(url)
                
                # 日期檢查
                if cutoff_date and post['time']:
                    try:
                        # 解析貼文時間 - 支援兩種格式
                        post_date = parse_threads_time(post['time'])
                        
                        if post_date and post_date < cutoff_date:
                            old_posts_in_this_round += 1
                            print(f"⏰ 貼文超出日期範圍: {url} ({post['time']}) - 跳過")
                            continue
                        else:
                            print(f"✅ 收集到貼文: {url} ({post['time']})")
                    except Exception as e:
                        print(f"⚠️ 解析貼文時間失敗: {post['time']}, 錯誤: {e}")
                        # 如果時間解析失敗，仍然收集該貼文
                        print(f"✅ 收集到貼文（時間解析失敗）: {url}")
                else:
                    print(f"✅ 收集到貼文: {url} ({post['time']})")
                
                post_data.append(post)
                new_urls_count += 1
            
            # 檢查連續超出日期的情況
            if cutoff_date and old_posts_in_this_round > 0:
                consecutive_old_posts += 1
                print(f"📅 第 {i+1} 次滾動：發現 {old_posts_in_this_round} 個超出日期的貼文 (連續 {consecutive_old_posts}/{max_consecutive_old_posts})")
                
                if consecutive_old_posts >= max_consecutive_old_posts:
                    print(f"🛑 連續 {max_consecutive_old_posts} 次滾動都發現超出日期的貼文，停止收集")
                    break
            else:
                consecutive_old_posts = 0  # 重置計數器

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
        if len(post_data) >= 1000:  # 從3000減少到1000，平衡數量和速度
            print(f"🛑 已收集到 {len(post_data)} 個貼文，達到上限，停止收集")
            break
        
        # 每30次滾動後，強制刷新頁面
        if i > 0 and i % 30 == 0:
            print(f"🔄 第 {i+1} 次滾動：強制刷新頁面...")
            driver.refresh()
            time.sleep(5)  # 從8秒減少到5秒
            # 重新搜尋 - 需要從外部傳入搜尋關鍵字
            # search_in_threads(driver, search_keyword)  # 這裡需要傳入正確的搜尋關鍵字
            time.sleep(3)  # 從4秒減少到3秒

    print(f"✅ 完成，共收集 {len(post_data)} 個貼文")
    print(f"📊 滾動次數: {i+1}, 智能停止: {'是' if no_new_content_count >= max_no_new_content else '否'}")
    return post_data



def extract_post_id_from_url(url):
    """從 Threads URL 中提取貼文 ID"""
    try:
        # 從 URL 中提取貼文 ID
        # 例如：https://www.threads.net/@user/post/ID
        match = re.search(r'/post/([^/?]+)', url)
        if match:
            return match.group(1)
        return None
    except Exception as e:
        print(f"⚠️ 從URL提取貼文ID失敗: {e}")
        return None

def extract_post_time(driver):
    """從 Threads 頁面中提取貼文時間"""
    try:
        # 方法1: 嘗試從 time 標籤的 datetime 屬性提取
        time_elements = driver.find_elements(By.CSS_SELECTOR, 'time[datetime]')
        if time_elements:
            for time_elem in time_elements:
                datetime_attr = time_elem.get_attribute('datetime')
                if datetime_attr:
                    try:
                        # 解析 ISO 8601 格式時間
                        dt = datetime.fromisoformat(datetime_attr.replace('Z', '+00:00'))
                        # 轉換為本地時間
                        local_dt = dt.astimezone().replace(tzinfo=None)
                        return local_dt.strftime('%Y-%m-%d')
                    except Exception as e:
                        print(f"⚠️ 解析 datetime 屬性失敗: {datetime_attr}, 錯誤: {e}")
                        continue
        
        # 方法2: 嘗試從 time 標籤的 title 屬性提取
        time_elements = driver.find_elements(By.CSS_SELECTOR, 'time[title]')
        if time_elements:
            for time_elem in time_elements:
                title_attr = time_elem.get_attribute('title')
                if title_attr:
                    try:
                        # 解析中文時間格式：2025年8月24日 星期日 上午4:29
                        match = re.search(r'(\d{4})年(\d{1,2})月(\d{1,2})日', title_attr)
                        if match:
                            year, month, day = match.groups()
                            return f"{year}-{month.zfill(2)}-{day.zfill(2)}"
                    except Exception as e:
                        print(f"⚠️ 解析 title 屬性失敗: {title_attr}, 錯誤: {e}")
                        continue
        
        # 方法3: 嘗試從顯示文字提取相對時間並轉換
        time_elements = driver.find_elements(By.CSS_SELECTOR, 'time span')
        if time_elements:
            for time_elem in time_elements:
                text = time_elem.text.strip()
                if text:
                    try:
                        # 解析相對時間：5天前、2小時前、1分鐘前等
                        relative_time = parse_relative_time(text)
                        if relative_time:
                            return relative_time.strftime('%Y-%m-%d')
                    except Exception as e:
                        print(f"⚠️ 解析相對時間失敗: {text}, 錯誤: {e}")
                        continue
        
        print("⚠️ 無法從頁面提取貼文時間")
        return None
        
    except Exception as e:
        print(f"❌ 提取貼文時間時發生錯誤: {e}")
        return None

def parse_relative_time(relative_text):
    """解析相對時間文字並轉換為絕對時間"""
    try:
        now = datetime.now()
        
        # 解析 "X天前"
        day_match = re.search(r'(\d+)天前', relative_text)
        if day_match:
            days = int(day_match.group(1))
            return now - timedelta(days=days)
        
        # 解析 "X小時前"
        hour_match = re.search(r'(\d+)小時前', relative_text)
        if hour_match:
            hours = int(hour_match.group(1))
            return now - timedelta(hours=hours)
        
        # 解析 "X分鐘前"
        minute_match = re.search(r'(\d+)分鐘前', relative_text)
        if minute_match:
            minutes = int(minute_match.group(1))
            return now - timedelta(minutes=minutes)
        
        # 解析 "剛剛"
        if '剛剛' in relative_text or 'now' in relative_text.lower():
            return now
        
        # 解析 "昨天"
        if '昨天' in relative_text or 'yesterday' in relative_text.lower():
            return now - timedelta(days=1)
        
        # 解析 "前天"
        if '前天' in relative_text:
            return now - timedelta(days=2)
        
        print(f"⚠️ 無法解析相對時間: {relative_text}")
        return None
        
    except Exception as e:
        print(f"❌ 解析相對時間時發生錯誤: {e}")
        return None

def crawl_single_url(driver, url, cookies):
    """爬取單一 Threads 貼文 URL - 改為模擬正常瀏覽流程"""
    # 🔥 修正：調回合理超時時間，增加反偵測
    driver.set_page_load_timeout(30)  # 調回 30 秒
    
    # 只在第一次調用時設置 cookies，避免重複設置
    if not hasattr(driver, '_cookies_set'):
        try:
            driver.get("https://www.threads.net")
            time.sleep(random.uniform(2, 4))  # 🔥 隨機延遲
            if cookies:
                for cookie in cookies:
                    try:
                        driver.add_cookie(cookie)
                    except:
                        pass
                driver.refresh()
                time.sleep(random.uniform(2, 4))  # 🔥 隨機延遲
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
            
            # 🔥 隨機延遲，避免被偵測為機器人，同時避免429錯誤
            delay = random.uniform(3, 8)  # 從1-3秒增加到3-8秒
            print(f"⏸️ 隨機延遲 {delay:.1f} 秒...")
            time.sleep(delay)
            
            # 🔥 改為模擬正常瀏覽流程，而不是直接跳轉
            print("🔄 模擬正常瀏覽流程，先訪問主頁...")
            
            # 步驟1: 先訪問 Threads 主頁
            driver.get("https://www.threads.net")
            time.sleep(random.uniform(3, 6))
            
            # 步驟2: 從主頁導航到目標貼文
            print(f"🔄 從主頁導航到目標貼文: {url}")
            driver.get(url)
            
            try:
                # 🔥 調回合理等待時間，增加隨機性
                wait_time = random.uniform(25, 35)  # 25-35 秒隨機等待
                print(f"⏳ 等待頁面元素載入，超時時間: {wait_time:.1f} 秒...")
                WebDriverWait(driver, wait_time).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, '.x6s0dn4.x78zum5.x1q0g3np'))
                )
            except TimeoutException:
                print("頁面載入超時")
                retry_count += 1
                time.sleep(random.uniform(3, 7))  # 🔥 隨機重試延遲
                continue
            
            time.sleep(random.uniform(3, 5))
            current_scrape_time = datetime.now()
            post_id = extract_post_id_from_url(url)
            
            if not post_id:
                print(f"無法從URL提取貼文ID: {url}")

            try:
                # 🔥 修正：提取貼文的實際時間
                main_post_time_str = extract_post_time(driver)
                if not main_post_time_str:
                    # 如果無法提取時間，使用當前時間作為備用
                    main_post_time_str = current_scrape_time.strftime("%Y-%m-%d")
                    print(f"⚠️ 無法提取貼文時間，使用當前時間: {main_post_time_str}")
                else:
                    print(f"✅ 成功提取貼文時間: {main_post_time_str}")
                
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
                        "時間": main_post_time_str  # 使用提取的貼文時間
                    })

                post_data = {
                    "source": "threads",
                    "threads_post_id": post_id,
                    "threads_post_url": url,
                    "主貼文": {
                        "用戶": unique_users[0] if unique_users else '',
                        "時間": main_post_time_str,  # 使用提取的貼文時間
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

def crawl_single_url_via_search(driver, url, cookies, legislator_name):
    """通過搜尋頁面爬取 Threads 貼文 - 模擬正常瀏覽行為"""
    # 🔥 修正：調回合理超時時間，增加反偵測
    driver.set_page_load_timeout(30)
    
    # 只在第一次調用時設置 cookies，避免重複設置
    if not hasattr(driver, '_cookies_set'):
        try:
            driver.get("https://www.threads.net")
            time.sleep(random.uniform(2, 4))
            if cookies:
                for cookie in cookies:
                    try:
                        driver.add_cookie(cookie)
                    except:
                        pass
                driver.refresh()
                time.sleep(random.uniform(2, 4))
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
            print(f"🔍 通過搜尋頁面爬取貼文: {url} (嘗試 {retry_count+1}/{max_retries})")
            
            # 🔥 隨機延遲
            delay = random.uniform(3, 8)
            print(f"⏸️ 隨機延遲 {delay:.1f} 秒...")
            time.sleep(delay)
            
            # 🔥 策略1: 先訪問搜尋頁面，模擬正常瀏覽
            print("🔄 策略1: 訪問搜尋頁面...")
            search_url = f"https://www.threads.net/search?q={legislator_name}"
            driver.get(search_url)
            time.sleep(random.uniform(4, 8))
            
            # 🔥 策略2: 在搜尋結果中尋找目標貼文
            print("🔄 策略2: 在搜尋結果中尋找目標貼文...")
            
            # 滾動搜尋結果頁面，尋找目標貼文
            post_found = False
            scroll_attempts = 0
            max_scroll_attempts = 100
            
            while not post_found and scroll_attempts < max_scroll_attempts:
                scroll_attempts += 1
                print(f"📜 搜尋結果頁面滾動 {scroll_attempts}/{max_scroll_attempts}...")
                
                # 檢查當前頁面是否有目標貼文
                try:
                    # 尋找所有貼文連結
                    post_links = driver.find_elements(By.CSS_SELECTOR, 'a[href*="/post/"]:not([href*="/media"])')
                    
                    for link in post_links:
                        href = link.get_attribute("href")
                        if href and url in href:
                            print(f"✅ 在搜尋結果中找到目標貼文: {href}")
                            post_found = True
                            break
                    
                    if post_found:
                        break
                        
                except Exception as e:
                    print(f"⚠️ 檢查貼文連結時出錯: {e}")
                
                # 滾動頁面載入更多內容
                driver.execute_script("window.scrollBy(0, 2000);")
                time.sleep(random.uniform(2, 4))
                
                # 每5次滾動後，滾動到頁面底部
                if scroll_attempts % 5 == 0:
                    driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                    time.sleep(random.uniform(3, 6))
                    driver.execute_script("window.scrollTo(0, document.body.scrollHeight - 3000);")
                    time.sleep(random.uniform(2, 4))
            
            if not post_found:
                print(f"⚠️ 在搜尋結果中未找到目標貼文，嘗試直接訪問...")
                # 如果搜尋失敗，回退到直接訪問
                driver.get(url)
                time.sleep(random.uniform(3, 6))
            
            # 等待頁面元素載入
            try:
                wait_time = random.uniform(20, 30)
                print(f"⏳ 等待頁面元素載入，超時時間: {wait_time:.1f} 秒...")
                WebDriverWait(driver, wait_time).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, '.x6s0dn4.x78zum5.x1q0g3np'))
                )
            except TimeoutException:
                print("頁面載入超時")
                retry_count += 1
                time.sleep(random.uniform(3, 7))
                continue
            
            # 如果成功載入，繼續處理
            print("✅ 頁面成功載入，開始提取資料...")
            break
            
        except Exception as e:
            print(f"❌ 爬取過程出錯: {e}")
            retry_count += 1
            time.sleep(random.uniform(3, 7))
            continue
    
    if retry_count >= max_retries:
        print(f"❌ 重試 {max_retries} 次後仍然失敗")
        return None, f"重試 {max_retries} 次後仍然失敗"
    
    # 繼續原有的資料提取邏輯...
    time.sleep(random.uniform(3, 5))
    current_scrape_time = datetime.now()
    post_id = extract_post_id_from_url(url)
    
    if not post_id:
        print(f"無法從URL提取貼文ID: {url}")
        return None, "無法提取貼文ID"

    try:
        # 🔥 修正：提取貼文的實際時間
        main_post_time_str = extract_post_time(driver)
        if not main_post_time_str:
            # 如果無法提取時間，使用當前時間作為備用
            main_post_time_str = current_scrape_time.strftime("%Y-%m-%d")
            print(f"⚠️ 無法提取貼文時間，使用當前時間: {main_post_time_str}")
        else:
            print(f"✅ 成功提取貼文時間: {main_post_time_str}")
        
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
                "時間": main_post_time_str  # 使用提取的貼文時間
            })

        post_data = {
            "source": "threads",
            "threads_post_id": post_id,
            "threads_post_url": url,
            "主貼文": {
                "用戶": unique_users[0] if unique_users else '',
                "時間": main_post_time_str,  # 使用提取的貼文時間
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
            return None, "主貼文內容為空"

    except Exception as e:
        print(f"處理頁面數據時出錯: {e}")
        return None, f"處理頁面數據時出錯: {e}"

def crawl_single_url_via_profile(driver, url, cookies, legislator_name):
    """通過個人資料頁面爬取 Threads 貼文 - 模擬正常瀏覽行為"""
    # 🔥 修正：調回合理超時時間，增加反偵測
    driver.set_page_load_timeout(30)
    
    # 只在第一次調用時設置 cookies，避免重複設置
    if not hasattr(driver, '_cookies_set'):
        try:
            driver.get("https://www.threads.net")
            time.sleep(random.uniform(2, 4))
            if cookies:
                for cookie in cookies:
                    try:
                        driver.add_cookie(cookie)
                    except:
                        pass
                driver.refresh()
                time.sleep(random.uniform(2, 4))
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
            print(f"👤 通過個人資料頁面爬取貼文: {url} (嘗試 {retry_count+1}/{max_retries})")
            
            # 🔥 隨機延遲
            delay = random.uniform(3, 8)
            print(f"⏸️ 隨機延遲 {delay:.1f} 秒...")
            time.sleep(delay)
            
            # 🔥 直接使用原本的貼文URL
            print("🔄 直接訪問貼文URL...")
            driver.get(url)
            time.sleep(random.uniform(3, 6))
            
            # 等待頁面元素載入
            try:
                wait_time = random.uniform(20, 30)
                print(f"⏳ 等待頁面元素載入，超時時間: {wait_time:.1f} 秒...")
                WebDriverWait(driver, wait_time).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, '.x6s0dn4.x78zum5.x1q0g3np'))
                )
            except TimeoutException:
                print("頁面載入超時")
                retry_count += 1
                time.sleep(random.uniform(3, 7))
                continue
            
            # 如果成功載入，繼續處理
            print("✅ 頁面成功載入，開始提取資料...")
            break
            
        except Exception as e:
            print(f"❌ 爬取過程出錯: {e}")
            retry_count += 1
            time.sleep(random.uniform(3, 7))
            continue
    
    if retry_count >= max_retries:
        print(f"❌ 重試 {max_retries} 次後仍然失敗")
        return None, f"重試 {max_retries} 次後仍然失敗"
    
    # 繼續原有的資料提取邏輯...
    time.sleep(random.uniform(3, 5))
    current_scrape_time = datetime.now()
    post_id = extract_post_id_from_url(url)
    
    if not post_id:
        print(f"無法從URL提取貼文ID: {url}")
        return None, "無法提取貼文ID"

    try:
        # 🔥 修正：提取貼文的實際時間
        main_post_time_str = extract_post_time(driver)
        if not main_post_time_str:
            # 如果無法提取時間，使用當前時間作為備用
            main_post_time_str = current_scrape_time.strftime("%Y-%m-%d")
            print(f"⚠️ 無法提取貼文時間，使用當前時間: {main_post_time_str}")
        else:
            print(f"✅ 成功提取貼文時間: {main_post_time_str}")
        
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
                "時間": main_post_time_str  # 使用提取的貼文時間
            })

        post_data = {
            "source": "threads",
            "threads_post_id": post_id,
            "threads_post_url": url,
            "主貼文": {
                "用戶": unique_users[0] if unique_users else '',
                "時間": main_post_time_str,  # 使用提取的貼文時間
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
            return None, "主貼文內容為空"

    except Exception as e:
        print(f"處理頁面數據時出錯: {e}")
        return None, f"處理頁面數據時出錯: {e}"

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
                            # 🔥 使用新的爬取策略：通過個人資料頁面來爬取貼文
                            post_data, error = crawl_single_url_via_profile(driver, url, cookies, name)
                            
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

def single_thread_crawl_posts(post_urls, cookies, output_path, driver, name=None, 
                       last_crawled_time=None, processed_post_ids=None, batch_save_size=10):
    """簡化單執行緒爬取貼文 - 每則貼文爬完立即儲存，支援批次儲存"""
    start_time = time.time()
    print(f"🚀 開始簡化單執行緒爬取，使用單個 WebDriver")
    print(f"💾 儲存策略: 每則貼文爬完立即儲存（節省記憶體）")
    print(f"📦 批次儲存: 每 {batch_save_size} 筆資料批次儲存一次")
    
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    # 載入現有資料
    existing_results = []
    if os.path.exists(output_path):
        try:
            with open(output_path, 'r', encoding='utf-8') as f:
                existing_results = json.load(f)
            print(f"✅ 已載入 {len(existing_results)} 筆現有資料")
        except Exception as e:
            print(f"⚠️ 載入現有資料時出錯: {e}")
    
    if not post_urls:
        print("⚠️ 沒有URL需要處理")
        return existing_results
    
    print(f"📊 共有 {len(post_urls)} 個URL需要處理")
    
    processed_count = 0
    failed_count = 0
    current_results = existing_results.copy()  # 複製現有資料
    last_save_count = len(existing_results)  # 記錄上次儲存時的資料數量
    
    try:
        # 簡化：單執行緒處理所有 URL，每則貼文爬完立即儲存
        for i, url in enumerate(post_urls, 1):
            print(f"📝 處理第 {i}/{len(post_urls)} 個 URL: {url}")
            
            try:
                # 🔥 智能速率控制 - 大幅增加延遲避免429錯誤
                if i < len(post_urls):  # 不是最後一個URL
                    # 隨機延遲8-15秒，模擬人類瀏覽行為
                    delay = random.uniform(8, 15)
                    print(f"⏸️ 智能延遲 {delay:.1f} 秒，避免觸發速率限制...")
                    time.sleep(delay)
                    
                    # 每處理10個URL後，額外休息30-60秒
                    if i % 10 == 0:
                        extra_rest = random.uniform(10, 20)
                        print(f"🔄 處理 {i} 個URL後，額外休息 {extra_rest:.1f} 秒...")
                        time.sleep(extra_rest)
                else:
                    print("🎉 最後一個URL處理完成，無需延遲")

                # 使用傳入的 driver 爬取單個 URL
                # 🔥 使用新的爬取策略：通過個人資料頁面來爬取貼文
                post_data, error = crawl_single_url_via_profile(driver, url, cookies, name)
                
                if post_data:
                    # 檢查是否需要過濾舊資料
                    should_add = True
                    if last_crawled_time:
                        main_post_time_str = post_data.get("主貼文", {}).get("時間", "")
                        try:
                            if main_post_time_str and isinstance(main_post_time_str, str):
                                main_post_time = datetime.strptime(main_post_time_str, '%Y-%m-%d')
                                if main_post_time <= last_crawled_time:
                                    print(f"⏭️ 跳過舊貼文: {url}, 日期為 {main_post_time.strftime('%Y-%m-%d')}")
                                    should_add = False
                                else:
                                    print(f"✅ 處理新貼文: {url}, 日期為 {main_post_time.strftime('%Y-%m-%d')}")
                            else:
                                print(f"⚠️ 貼文時間格式異常: {main_post_time_str}")
                        except Exception as e:
                            print(f"⚠️ 解析貼文時間時出錯: {e}")
                    
                    if should_add:
                        # 🔥 立即添加到結果
                        current_results.append(post_data)
                        processed_count += 1
                        
                        # 檢查是否需要批次儲存
                        if processed_count % batch_save_size == 0:
                            try:
                                with open(output_path, 'w', encoding='utf-8') as f:
                                    json.dump(current_results, f, ensure_ascii=False, indent=2)
                                last_save_count = len(current_results)
                                # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                                try:
                                    print(f"💾 批次儲存: 成功爬取並儲存第 {processed_count} 筆資料，當前共 {len(current_results)} 筆")
                                except (ValueError, OSError):
                                    pass  # 忽略 I/O 錯誤
                                
                                # 記憶體使用監控
                                import psutil
                                process = psutil.Process()
                                memory_mb = process.memory_info().rss / 1024 / 1024
                                try:
                                    print(f"📊 記憶體使用: {memory_mb:.1f} MB")
                                except (ValueError, OSError):
                                    pass  # 忽略 I/O 錯誤
                                
                            except Exception as save_error:
                                # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                                try:
                                    print(f"❌ 批次儲存失敗: {save_error}")
                                except (ValueError, OSError):
                                    pass  # 忽略 I/O 錯誤
                        else:
                            # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                            try:
                                print(f"✅ 成功爬取第 {processed_count} 筆資料，當前共 {len(current_results)} 筆")
                            except (ValueError, OSError):
                                pass  # 忽略 I/O 錯誤
                    else:
                        # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                        try:
                            print(f"⏭️ 貼文被過濾，不添加到結果中")
                        except (ValueError, OSError):
                            pass  # 忽略 I/O 錯誤
                else:
                    failed_count += 1
                    # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                    try:
                        print(f"❌ 爬取失敗: {error}")
                    except (ValueError, OSError):
                        pass  # 忽略 I/O 錯誤
                
                # 簡單延遲，避免過於頻繁的請求
                time.sleep(2)
                 
            except Exception as e:
                failed_count += 1
                # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                try:
                    print(f"❌ 處理 URL 時發生錯誤: {e}")
                except (ValueError, OSError):
                    pass  # 忽略 I/O 錯誤
                # 簡化：只記錄錯誤，不嘗試重新初始化driver
        
        # 最終儲存（確保所有資料都被儲存）
        if len(current_results) > last_save_count:
            try:
                with open(output_path, 'w', encoding='utf-8') as f:
                    json.dump(current_results, f, ensure_ascii=False, indent=2)
                # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                try:
                    print(f"💾 最終儲存: 儲存剩餘 {len(current_results) - last_save_count} 筆資料")
                except (ValueError, OSError):
                    pass  # 忽略 I/O 錯誤
            except Exception as save_error:
                # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                try:
                    print(f"❌ 最終儲存失敗: {save_error}")
                except (ValueError, OSError):
                    pass  # 忽略 I/O 錯誤
        
        # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
        try:
            print(f"🎉 所有URL處理完成！最終統計：成功 {processed_count} 個，失敗 {failed_count} 個")
        except (ValueError, OSError):
            pass  # 忽略 I/O 錯誤
        
    except Exception as e:
        # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
        try:
            print(f"❌ 單執行緒爬取過程中發生錯誤: {e}")
            import traceback
            traceback.print_exc()
        except (ValueError, OSError):
            pass  # 忽略 I/O 錯誤
        
        # 發生錯誤時也要儲存已爬取的資料
        if len(current_results) > last_save_count:
            try:
                with open(output_path, 'w', encoding='utf-8') as f:
                    json.dump(current_results, f, ensure_ascii=False, indent=2)
                # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                try:
                    print(f"💾 錯誤恢復儲存: 儲存已爬取的 {len(current_results)} 筆資料")
                except (ValueError, OSError):
                    pass  # 忽略 I/O 錯誤
            except Exception as save_error:
                # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                try:
                    print(f"❌ 錯誤恢復儲存失敗: {save_error}")
                except (ValueError, OSError):
                    pass  # 忽略 I/O 錯誤
    
    total_time = time.time() - start_time
    # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
    try:
        print(f"🎉 簡化單執行緒爬取完成! 共處理 {len(post_urls)} 個URL，成功 {processed_count} 個，失敗 {failed_count} 個，耗時 {total_time:.1f} 秒")
        print(f"💾 最終資料已儲存到: {output_path}")
    except (ValueError, OSError):
        pass  # 忽略 I/O 錯誤
    
    return current_results

def crawl_threads_all_in_one(name, output_dir=None, headless=True, num_threads=1, last_crawled_time=None, ext_driver=None, ext_cookies=None, skip_url_collection=False, keywords=None, target_type="legislator"):
    """
    Threads 爬蟲主函數 - 簡化單執行緒單瀏覽器版本，支援多關鍵字搜尋
    
    參數:
        name: 主要搜尋關鍵字
        output_dir: 輸出目錄
        headless: 是否使用無頭模式
        num_threads: 執行緒數量（已棄用，改為單執行緒）
        last_crawled_time: 上次爬取時間
        ext_driver: 外部WebDriver（已棄用）
        ext_cookies: 外部cookies
        skip_url_collection: 是否跳過URL收集，直接使用現有href文件
        keywords: 額外的搜尋關鍵字列表
        
    返回:
        dict: 爬取結果
    """
    # 設定輸出目錄 - 儲存到 backend/crawler 目錄下
    if output_dir is None:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        # 使用當前 crawler 目錄
        href_dir = os.path.join(current_dir, 'href', 'threads')
        data_dir = os.path.join(current_dir, 'data', 'threads', target_type)
    else:
        href_dir = os.path.join(output_dir, 'href', 'threads')
        data_dir = os.path.join(output_dir, 'data', 'threads', target_type)
    
    os.makedirs(href_dir, exist_ok=True)
    os.makedirs(data_dir, exist_ok=True)
    
    print(f"🧵 Threads 爬取: {name}")
    print(f"📁 使用路徑: href_dir={href_dir}, data_dir={data_dir}")
    print(f"🔄 URL收集: {'跳過' if skip_url_collection else '執行'}")
    print(f"🚀 模式: 簡化單執行緒單瀏覽器（無WebDriver池）")

    # 🔥 簡化：使用單個WebDriver實例，無池管理
    driver = None
    cookies = None
    post_urls = []

    try:
        # 步驟1: 搜尋並收集URL（單執行緒）或讀取現有URL
        if skip_url_collection:
            # 跳過URL收集，直接讀取現有文件
            href_file_path = os.path.join(href_dir, f"{name}.json")
            if os.path.exists(href_file_path):
                try:
                    with open(href_file_path, 'r', encoding='utf-8') as f:
                        post_urls = json.load(f)
                    print(f"✅ 讀取現有URL文件: {name}, 共 {len(post_urls)} 個URL")
                except Exception as e:
                    print(f"❌ 讀取現有URL文件失敗: {e}")
                    return {
                        'name': name,
                        'platform': 'threads',
                        'url_count': 0,
                        'video_count': 0,
                        'status': 'error',
                        'error': f'讀取現有URL文件失敗: {e}'
                    }
            else:
                print(f"❌ 找不到現有URL文件: {href_file_path}")
                return {
                    'name': name,
                    'platform': 'threads',
                    'url_count': 0,
                    'video_count': 0,
                    'status': 'no_urls_found',
                    'error': '找不到現有URL文件'
                }
        else:
            # 步驟1: 初始化單個WebDriver並登入（只執行一次）
            if ext_driver is not None and ext_cookies is not None:
                # 🔥 使用外部傳入的瀏覽器和 cookies
                driver = ext_driver
                cookies = ext_cookies
                print("✅ 使用外部傳入的瀏覽器和 cookies，跳過初始化步驟")
            else:
                # 創建新的瀏覽器實例
                print("🔐 初始化瀏覽器並登入 Threads...")
                driver = initialize_driver(headless=headless, thread_id=1)
                
                if ext_cookies is None:
                    print("🔐 使用帳號 a102358575@gmail.com 登入 Threads...")
                    cookies = login_to_threads(driver, "a102358575@gmail.com", "A1B2C3D4E5F6G7H8I9")
                    print("✅ 登入成功，瀏覽器已準備就緒")
                else:
                    cookies = ext_cookies
                    print("✅ 使用外部 cookies")
            
            # 步驟2: 執行多關鍵字URL收集（使用同一個瀏覽器實例）
            # 準備搜尋關鍵字列表
            search_keywords = [name]
            if keywords:
                search_keywords.extend(keywords)
            
            print(f"🔍 將使用 {len(search_keywords)} 個關鍵字進行Threads搜尋: {search_keywords}")
            
            all_post_urls = []  # 使用list儲存字典物件
            
            try:
                for keyword_index, current_keyword in enumerate(search_keywords):
                    print(f"🔄 使用關鍵字 {keyword_index + 1}/{len(search_keywords)}: {current_keyword}")
                    
                    search_in_threads(driver, current_keyword)
                    # 收集URL
                    keyword_urls = scrape_post_urls_with_time(driver, max_scroll_attempts=1000, cutoff_date=last_crawled_time)
                    if keyword_urls:
                        # 避免重複URL - 使用 set 來追蹤已存在的 URL
                        existing_urls = set()
                        for existing_item in all_post_urls:
                            if isinstance(existing_item, dict) and 'url' in existing_item:
                                existing_urls.add(existing_item['url'])
                        
                        for item in keyword_urls:
                            if isinstance(item, dict) and 'url' in item:
                                if item['url'] not in existing_urls:
                                    all_post_urls.append(item)
                                    existing_urls.add(item['url'])
                        print(f"✅ 關鍵字 '{current_keyword}' 收集到 {len(keyword_urls)} 個URL，累計: {len(all_post_urls)} 個")
                    else:
                        print(f"⚠️ 關鍵字 '{current_keyword}' 沒有收集到URL")
                
                # 直接使用list
                post_urls = all_post_urls
                print(f"🎉 多關鍵字搜尋完成，總共收集到 {len(post_urls)} 個唯一URL")
                
            except Exception as e:
                print(f"❌ URL收集失敗: {e}")
                return {
                    'name': name,
                    'platform': 'threads',
                    'url_count': 0,
                    'video_count': 0,
                    'status': 'error',
                    'error': f'URL收集失敗: {e}'
                }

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

        # 步驟3: 退出瀏覽器（如果有的話），使用多執行緒不登入爬取內容
        print(f"🚀 開始多執行緒不登入爬取 {len(post_urls)} 個貼文內容...")
        
        # 退出瀏覽器（只有在有瀏覽器的情況下）
        if driver:
            try:
                driver.quit()
                print("✅ 瀏覽器已退出")
            except:
                pass
        
        # 從post_urls中提取URL列表（支援你的JSON格式）
        url_list = []
        for post_data in post_urls:
            if isinstance(post_data, dict) and 'url' in post_data:
                url_list.append(post_data['url'])
                print(f"✅ 提取URL: {post_data['url']} (時間: {post_data.get('time', 'N/A')})")
            elif isinstance(post_data, str):
                url_list.append(post_data)
                print(f"✅ 提取URL: {post_data}")

        print(f"提取到 {len(url_list)} 個有效URL")
        
        # 使用多執行緒不登入爬取
        print("🔄 使用多執行緒不登入模式進行內容抓取...")
        
        try:
            # 使用多執行緒爬取函數，傳遞 URL 文件路徑
            href_file_path = os.path.join(href_dir, f"{name}.json")
            result = crawl_threads_without_login([name], data_dir, num_threads=6, url_file_path=href_file_path)
        except Exception as e:
            print(f"❌ 內容抓取失敗: {e}")
            return {
                'name': name,
                'platform': 'threads',
                'url_count': len(post_urls),
                'video_count': 0,
                'status': 'error',
                'error': f'內容抓取失敗: {e}'
            }

        # 統計多執行緒爬取結果（數據已經即時儲存）
        video_count = 0
        if result and result.get('status') == 'success':
            # 從多執行緒結果中統計
            video_count = result.get('success_count', 0)
            print(f"✅ 多執行緒爬取完成，數據已即時儲存到 {data_dir}")
        else:
            # 備用：檢查數據文件
            data_file_path = os.path.join(data_dir, f"{name}.json")
            if os.path.exists(data_file_path):
                try:
                    with open(data_file_path, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        if isinstance(data, list):
                            video_count = len(data)
                            print(f"✅ 從文件讀取到 {video_count} 筆數據")
                except Exception as e:
                    print(f"⚠️ 讀取數據檔案失敗: {e}")

        print(f"🎉 多執行緒爬取完成！共處理 {len(post_urls)} 個URL，成功抓取 {video_count} 筆資料")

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
        # 瀏覽器已經在步驟3中退出，這裡不需要再關閉
        print("ℹ️ 瀏覽器已在步驟3中退出，清理完成")

def crawl_multiple_legislators_threads_single_login(legislator_names, output_dir, headless=True, num_threads=6, last_crawled_time=None, skip_url_collection=False):
    """
    爬取多個立委的 Threads 資料 - 一次性登入版本
    
    採用一次性登入策略：
    1. 一次性登入 Threads
    2. 順序處理所有立委的資料
    
    參數:
        legislator_names: 立委名稱列表
        output_dir: 輸出目錄
        headless: 是否使用無頭模式
        num_threads: 執行緒數量（已棄用，改為單執行緒）
        last_crawled_time: 上次爬取時間
        skip_url_collection: 是否跳過URL收集
        
    返回:
        dict: 爬取結果統計
    """
    print(f"🚀 開始一次性登入爬取 {len(legislator_names)} 個立委的 Threads 資料")
    print(f"📋 立委列表: {', '.join(legislator_names)}")
    print(f"🔧 配置: headless={headless}, 一次性登入策略")
    
    results = {}
    total_urls = 0
    total_posts = 0
    
    # 初始化單個 WebDriver 和登入
    driver = None
    cookies = None
    
    try:
        if not skip_url_collection:
            # 階段1: 一次性登入並收集所有立委的 URL
            print("\n" + "="*60)
            print("🔍 階段1: 一次性登入並收集所有立委的 URL")
            print("="*60)
            
            # 初始化 WebDriver 並登入
            print("🔐 初始化 WebDriver 並登入 Threads...")
            driver = initialize_driver(headless=headless, thread_id=1)
            cookies = login_to_threads(driver, "a102358575@gmail.com", "A1B2C3D4E5F6G7H8I9")
            
            if not cookies:
                print("❌ 登入失敗，無法繼續")
                return {}
            
            print("✅ 登入成功，開始收集 URL...")
            
            # 順序收集每個立委的 URL
            for i, name in enumerate(legislator_names, 1):
                print(f"\n📊 收集第 {i}/{len(legislator_names)} 個立委的 URL: {name}")
                
                try:
                    # 搜尋並收集 URL
                    search_in_threads(driver, name)
                    keyword_urls = scrape_post_urls_with_time(driver, max_scroll_attempts=1000, cutoff_date=last_crawled_time)
                    
                    if keyword_urls:
                        # 儲存 URL 到文件
                        current_dir = os.path.dirname(os.path.abspath(__file__))
                        href_dir = os.path.join(current_dir, 'href', 'threads')
                        os.makedirs(href_dir, exist_ok=True)
                        
                        href_file_path = os.path.join(href_dir, f"{name}.json")
                        with open(href_file_path, 'w', encoding='utf-8') as f:
                            json.dump(keyword_urls, f, ensure_ascii=False, indent=2)
                        
                        url_count = len(keyword_urls)
                        total_urls += url_count
                        print(f"✅ {name}: 收集到 {url_count} 個 URL")
                        
                        results[name] = {
                            'status': 'url_collected',
                            'url_count': url_count,
                            'post_count': 0
                        }
                    else:
                        print(f"⚠️ {name}: 沒有收集到 URL")
                        results[name] = {
                            'status': 'no_urls',
                            'url_count': 0,
                            'post_count': 0
                        }
                        
                except Exception as e:
                    print(f"❌ 收集 {name} URL 失敗: {e}")
                    results[name] = {
                        'status': 'error',
                        'error': str(e),
                        'url_count': 0,
                        'post_count': 0
                    }
        
        # 階段2: 一次性登入並爬取所有立委的資料
        print("\n" + "="*60)
        print("📝 階段2: 一次性登入並爬取所有立委的資料")
        print("="*60)
        
        # 如果還沒有登入，現在登入
        if not driver or not cookies:
            print("🔐 初始化 WebDriver 並登入 Threads...")
            driver = initialize_driver(headless=headless, thread_id=1)
            cookies = login_to_threads(driver, "a102358575@gmail.com", "A1B2C3D4E5F6G7H8I9")
            
            if not cookies:
                print("❌ 登入失敗，無法繼續")
                return results
        
        print("✅ 登入成功，開始爬取資料...")
        
        # 順序爬取每個立委的資料
        for i, name in enumerate(legislator_names, 1):
            print(f"\n📊 爬取第 {i}/{len(legislator_names)} 個立委的資料: {name}")
            
            try:
                # 讀取 URL 文件
                current_dir = os.path.dirname(os.path.abspath(__file__))
                href_file_path = os.path.join(current_dir, 'href', 'threads', f"{name}.json")
                
                if not os.path.exists(href_file_path):
                    print(f"⚠️ {name}: 沒有找到 URL 文件，跳過")
                    if name not in results:
                        results[name] = {'status': 'no_urls', 'url_count': 0, 'post_count': 0}
                    continue
                
                with open(href_file_path, 'r', encoding='utf-8') as f:
                    post_urls = json.load(f)
                
                if not post_urls:
                    print(f"⚠️ {name}: URL 文件為空，跳過")
                    if name not in results:
                        results[name] = {'status': 'no_urls', 'url_count': 0, 'post_count': 0}
                    continue
                
                print(f"📝 {name}: 開始爬取 {len(post_urls)} 個 URL 的資料...")
                
                # 爬取資料
                post_count = single_thread_crawl_posts(
                    post_urls, 
                    cookies, 
                    os.path.join(current_dir, 'data', 'threads', target_type, f"{name}.json"),
                    driver,
                    name=name,
                    last_crawled_time=last_crawled_time
                )
                
                total_posts += post_count
                print(f"✅ {name}: 爬取到 {post_count} 個貼文")
                
                if name in results:
                    results[name]['post_count'] = post_count
                    results[name]['status'] = 'completed'
                else:
                    results[name] = {
                        'status': 'completed',
                        'url_count': len(post_urls),
                        'post_count': post_count
                    }
                    
            except Exception as e:
                print(f"❌ 爬取 {name} 資料失敗: {e}")
                if name in results:
                    results[name]['status'] = 'error'
                    results[name]['error'] = str(e)
                else:
                    results[name] = {
                        'status': 'error',
                        'error': str(e),
                        'url_count': 0,
                        'post_count': 0
                    }
    
    finally:
        # 清理 WebDriver
        if driver:
            try:
                driver.quit()
                print("🧹 WebDriver 已關閉")
            except:
                pass
    
    # 統計結果
    print("\n" + "="*60)
    print("📊 爬取完成統計")
    print("="*60)
    print(f"🎯 總立委數: {len(legislator_names)}")
    print(f"🔗 總 URL 數: {total_urls}")
    print(f"📝 總貼文數: {total_posts}")
    
    success_count = sum(1 for r in results.values() if r.get('status') == 'completed')
    print(f"✅ 成功: {success_count}/{len(legislator_names)}")
    
    return results

def crawl_multiple_legislators_threads(legislator_names, output_dir, headless=True, num_threads=6, last_crawled_time=None, skip_url_collection=False):
    """
    爬取多個立委的 Threads 資料 - 單執行緒版本
    
    採用兩階段策略：
    1. 單執行緒收集每個立委的 URL
    2. 單執行緒爬取內容（更穩定，避免反爬蟲）
    
    參數:
        legislator_names: 立委名稱列表
        output_dir: 輸出目錄
        headless: 是否使用無頭模式
        num_threads: 執行緒數量（已棄用，改為單執行緒）
        last_crawled_time: 上次爬取時間
        
    返回:
        dict: 爬取結果統計
    """
    print(f"🚀 開始爬取 {len(legislator_names)} 個立委的 Threads 資料")
    print(f"📋 立委列表: {', '.join(legislator_names)}")
    print(f"🔧 配置: headless={headless}, 內容爬取: 單執行緒")
    
    results = {}
    total_urls = 0
    total_posts = 0
    
    try:
        all_urls = {}  # 儲存每個立委的 URL 列表
        
        if not skip_url_collection:
            # 階段1: 單執行緒收集所有立委的 URL
            print("\n" + "="*60)
            print("🔍 階段1: 單執行緒收集所有立委的 URL")
            print("="*60)
            
            for i, name in enumerate(legislator_names, 1):
                print(f"\n📊 處理第 {i}/{len(legislator_names)} 個立委: {name}")
                
                try:
                    # 單執行緒收集 URL
                    result = crawl_threads_all_in_one(
                        name=name,
                        output_dir=output_dir,
                        headless=headless,
                        num_threads=1,  # URL 收集階段只用 1 個執行緒
                        last_crawled_time=last_crawled_time,
                        skip_url_collection=False  # URL 收集階段需要登入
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
        else:
            # 跳過URL收集，直接讀取現有URL文件
            print("\n" + "="*60)
            print("⏭️ 跳過URL收集階段，直接讀取現有URL文件")
            print("="*60)
            
            for i, name in enumerate(legislator_names, 1):
                print(f"\n📊 檢查第 {i}/{len(legislator_names)} 個立委的URL文件: {name}")
                
                # 檢查現有URL文件
                current_dir = os.path.dirname(os.path.abspath(__file__))
                href_dir = os.path.join(current_dir, 'href', 'threads')
                href_file_path = os.path.join(href_dir, f"{name}.json")
                
                if os.path.exists(href_file_path):
                    try:
                        with open(href_file_path, 'r', encoding='utf-8') as f:
                            url_data = json.load(f)
                        
                        # 計算URL數量
                        url_count = len(url_data) if isinstance(url_data, list) else 0
                        all_urls[name] = url_count
                        total_urls += url_count
                        print(f"✅ {name}: 找到 {url_count} 個現有URL")
                    except Exception as e:
                        print(f"❌ {name}: 讀取URL文件失敗: {e}")
                        all_urls[name] = 0
                else:
                    print(f"❌ {name}: 找不到URL文件: {href_file_path}")
                    all_urls[name] = 0
            
            print(f"\n📊 URL文件檢查完成，總計找到 {total_urls} 個URL")
        
        # 階段2: 多執行緒爬取內容
        if total_urls > 0:
            print("\n" + "="*60)
            print("🚀 階段2: 多執行緒爬取內容")
            print("="*60)
            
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
                            last_crawled_time=last_crawled_time,
                            skip_url_collection=True  # 內容爬取階段跳過登入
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

def crawl_threads_without_login(legislator_names, output_dir="output", num_threads=6, url_file_path=None):
    """不登入多執行緒爬取 - 每抓一個URL就儲存一次"""
    print("🚀 開始不登入多執行緒 Threads 爬取")
    print("="*60)
    print(f"執行緒數: {num_threads}")
    print(f"立委數量: {len(legislator_names)}")
    
    results = {}
    total_urls = 0
    total_posts = 0
    
    try:
        # 創建輸出目錄
        if not os.path.exists(output_dir):
            os.makedirs(output_dir)
        
        # 如果有 URL 文件路徑，直接處理 URL 文件
        if url_file_path and os.path.exists(url_file_path):
            print(f"\n📝 階段1: 讀取已收集的 URL 文件")
            print("-"*40)
            print(f"URL 文件: {url_file_path}")
            
            # 讀取 URL 文件
            with open(url_file_path, 'r', encoding='utf-8') as f:
                url_data = json.load(f)
            
            # 提取 URL 列表
            post_urls = []
            for item in url_data:
                if isinstance(item, dict) and 'url' in item:
                    post_urls.append(item['url'])
                elif isinstance(item, str):
                    post_urls.append(item)
            
            print(f"從文件讀取到 {len(post_urls)} 個 URL")
            
            # 階段2: 多執行緒爬取貼文內容，每抓一個就儲存
            print(f"\n🚀 階段2: 多執行緒爬取 {len(post_urls)} 個貼文內容（即時儲存）")
            print("-"*40)
            
            # 為每個立委創建數據文件
            data_files = {}
            for name in legislator_names:
                data_file_path = os.path.join(output_dir, f"{name}.json")
                data_files[name] = data_file_path
                # 初始化空文件
                with open(data_file_path, 'w', encoding='utf-8') as f:
                    json.dump([], f, ensure_ascii=False, indent=2)
            
            # 創建URL隊列
            url_queue = queue.Queue()
            for url in post_urls:
                url_queue.put(url)
            
            # 統計變數
            success_count = 0
            error_count = 0
            result_lock = threading.Lock()
            
            def worker(worker_id):
                """工作執行緒函數 - 即時儲存版本"""
                nonlocal success_count, error_count
                print(f"🔄 執行緒 {worker_id} 開始工作")
                
                while True:
                    try:
                        url = url_queue.get_nowait()
                    except queue.Empty:
                        break
                    
                    try:
                        print(f"   📝 執行緒 {worker_id} 處理: {url}")
                        
                        # 爬取單個URL
                        result = crawl_single_url_without_login(url, output_dir, worker_id)
                        
                        # 如果成功，立即儲存到文件
                        if result.get('status') == 'success' and 'data' in result:
                            with result_lock:
                                # 找到對應的立委數據文件
                                for name in legislator_names:
                                    data_file_path = data_files[name]
                                    
                                    # 讀取現有數據
                                    try:
                                        with open(data_file_path, 'r', encoding='utf-8') as f:
                                            existing_data = json.load(f)
                                    except:
                                        existing_data = []
                                    
                                    # 添加新數據
                                    if isinstance(result['data'], list):
                                        existing_data.extend(result['data'])
                                    else:
                                        existing_data.append(result['data'])
                                    
                                    # 寫回文件
                                    with open(data_file_path, 'w', encoding='utf-8') as f:
                                        json.dump(existing_data, f, ensure_ascii=False, indent=2)
                                
                                success_count += 1
                                print(f"   ✅ 執行緒 {worker_id} 完成並儲存: {url}")
                        else:
                            with result_lock:
                                error_count += 1
                                print(f"   ❌ 執行緒 {worker_id} 失敗: {url} - {result.get('error', '未知錯誤')}")
                        
                    except Exception as e:
                        with result_lock:
                            error_count += 1
                            print(f"   ❌ 執行緒 {worker_id} 錯誤: {url} - {e}")
                    finally:
                        url_queue.task_done()
                    
                    # 隨機延遲避免被限制
                    time.sleep(random.uniform(1, 3))
                
                print(f"🔄 執行緒 {worker_id} 完成工作")
            
            # 創建並啟動執行緒
            threads = []
            for i in range(min(num_threads, len(post_urls))):
                t = threading.Thread(target=worker, args=(i+1,))
                t.start()
                threads.append(t)
            
            # 等待所有執行緒完成
            for t in threads:
                t.join()
            
            # 統計結果
            print(f"\n📊 爬取結果統計")
            print(f"總URL數: {len(post_urls)}")
            print(f"成功數: {success_count}")
            print(f"失敗數: {error_count}")
            print(f"成功率: {(success_count/len(post_urls))*100:.1f}%")
            
            # 統計各立委的結果
            print(f"\n📊 立委處理結果")
            for name in legislator_names:
                data_file_path = data_files[name]
                try:
                    with open(data_file_path, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    post_count = len(data)
                    print(f"  {name}: {post_count} 筆數據已儲存到 {data_file_path}")
                except:
                    print(f"  {name}: 無法讀取數據文件")
            
            print(f"🎉 多執行緒爬取完成！共處理 {len(post_urls)} 個URL，成功抓取 {success_count} 筆資料")
            
            return {
                'status': 'success',
                'total_urls': len(post_urls),
                'success_count': success_count,
                'error_count': error_count,
                'results': []  # 不再返回所有結果，因為已經即時儲存
            }
        
        else:
            print("❌ 沒有找到 URL 文件，無法進行多執行緒爬取")
            return {
                'status': 'error',
                'error': '沒有找到 URL 文件',
                'total_urls': 0,
                'success_count': 0,
                'error_count': 0,
                'results': []
            }
        
    except Exception as e:
        print(f"❌ 不登入爬取過程中發生錯誤: {e}")
        import traceback
        traceback.print_exc()
        
        # 返回錯誤結果
        for name in legislator_names:
            results[name] = {
                'url_count': 0,
                'post_count': 0,
                'status': 'error',
                'error': str(e)
            }
        
        return results

def crawl_single_url_without_login(url, output_dir, worker_id):
    """不登入爬取單個URL - 使用現有的 Selenium 抓取邏輯"""
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.webdriver.support import expected_conditions as EC
        from bs4 import BeautifulSoup
        import time
        import random
        import re
        
        # 設置 Chrome 選項
        chrome_options = Options()
        chrome_options.add_argument('--headless')
        chrome_options.add_argument('--no-sandbox')
        chrome_options.add_argument('--disable-dev-shm-usage')
        chrome_options.add_argument('--disable-gpu')
        chrome_options.add_argument('--window-size=1920,1080')
        chrome_options.add_argument('--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36')
        
        driver = None
        try:
            # 創建 WebDriver
            driver = webdriver.Chrome(options=chrome_options)
            
            # 直接訪問 URL，不登入
            print(f"   🔗 執行緒 {worker_id} 訪問: {url}")
            driver.get(url)
            
            # 等待頁面載入
            time.sleep(random.uniform(3, 5))
            
            # 使用現有的 Selenium 抓取邏輯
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
            
            # 如果沒有獲取到足夠的數據，嘗試滾動
            if not unique_users or not unique_article:
                print(f"   ⚠️ 執行緒 {worker_id} 數據不足，嘗試滾動...")
                driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                time.sleep(2)
                driver.execute_script("window.scrollTo(0, 0);")
                time.sleep(2)
                
                # 重新抓取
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
            
            # 處理數據
            final_likes = [likes[i] if i < len(likes) else 0 for i in range(len(unique_article))]
            user_comments = [comment.replace('\xa0', ' ').replace('\n', ' ').replace('翻譯', '') for comment in unique_article]

            # 確保用戶和評論數量匹配
            for i in range(len(user_comments)):
                if i >= len(unique_users):
                    unique_users.append('')

            # 提取主貼文內容
            main_content = user_comments[0] if user_comments else ''
            main_user = unique_users[0] if unique_users else ''
            main_likes = final_likes[0] if final_likes else 0
            
            # 提取時間（嘗試多種方法）
            main_post_time_str = ''
            try:
                time_elements = driver.find_elements(By.CSS_SELECTOR, 'time[datetime]')
                if time_elements:
                    main_post_time_str = time_elements[0].get_attribute('datetime')
                else:
                    time_elements = driver.find_elements(By.CSS_SELECTOR, 'time[title]')
                    if time_elements:
                        main_post_time_str = time_elements[0].get_attribute('title')
                    else:
                        time_elements = driver.find_elements(By.CSS_SELECTOR, 'time span')
                        if time_elements:
                            main_post_time_str = time_elements[0].text
            except:
                pass
            
            if main_content and main_user:
                # 提取回覆內容
                replies = []
                for i in range(1, len(user_comments)):  # 從索引1開始，跳過主貼文
                    if i < len(unique_users) and i < len(final_likes):
                        reply_data = {
                            'url': url,
                            'content': user_comments[i],
                            'user': unique_users[i],
                            'time': main_post_time_str,  # 使用主貼文時間
                            'platform': 'threads',
                            'likes': final_likes[i],
                            'comments': 0,  # 回覆沒有子回覆
                            'shares': 0,
                            'is_reply': True  # 標記為回覆
                        }
                        replies.append(reply_data)
                
                # 創建主貼文數據
                main_post_data = {
                    'url': url,
                    'content': main_content,
                    'user': main_user,
                    'time': main_post_time_str,
                    'platform': 'threads',
                    'likes': main_likes,
                    'comments': len(replies),  # 回覆數量
                    'shares': 0,
                    'is_reply': False  # 標記為主貼文
                }
                
                # 合併主貼文和回覆
                all_data = [main_post_data] + replies
                
                return {
                    'url': url,
                    'status': 'success',
                    'worker_id': worker_id,
                    'data': all_data
                }
            else:
                return {
                    'url': url,
                    'status': 'no_content',
                    'worker_id': worker_id,
                    'error': '無法提取貼文內容'
                }
                
        finally:
            if driver:
                driver.quit()
                
    except Exception as e:
        return {
            'url': url,
            'status': 'error',
            'worker_id': worker_id,
            'error': str(e)
        }

def extract_threads_post_content(driver, url):
    """提取 Threads 貼文內容"""
    try:
        # 提取貼文內容的 JavaScript 代碼
        js_code = """
        function extractPostContent() {
            const result = {
                url: arguments[0],
                content: '',
                user: '',
                time: '',
                platform: 'threads',
                title: '',
                likes: 0,
                comments: 0,
                shares: 0
            };
            
            // 提取貼文內容
            const contentElement = document.querySelector('[data-testid="post-text"]') || 
                                 document.querySelector('div[dir="auto"]') ||
                                 document.querySelector('span[dir="auto"]');
            if (contentElement) {
                result.content = contentElement.textContent || contentElement.innerText || '';
            }
            
            // 提取用戶名
            const userElement = document.querySelector('a[href*="/@"]') ||
                               document.querySelector('[data-testid="post-author"]');
            if (userElement) {
                result.user = userElement.textContent || userElement.innerText || '';
            }
            
            // 提取時間
            const timeElement = document.querySelector('time');
            if (timeElement) {
                result.time = timeElement.getAttribute('datetime') || timeElement.textContent || '';
            }
            
            // 提取標題（如果有）
            const titleElement = document.querySelector('h1') || document.querySelector('h2');
            if (titleElement) {
                result.title = titleElement.textContent || titleElement.innerText || '';
            }
            
            // 提取互動數據
            const likeElement = document.querySelector('[aria-label*="like"]') || 
                               document.querySelector('[aria-label*="Like"]');
            if (likeElement) {
                const likeText = likeElement.getAttribute('aria-label') || '';
                const likeMatch = likeText.match(/(\d+)/);
                if (likeMatch) {
                    result.likes = parseInt(likeMatch[1]) || 0;
                }
            }
            
            return result;
        }
        
        return extractPostContent(arguments[0]);
        """
        
        # 執行 JavaScript 提取內容
        result = driver.execute_script(js_code, url)
        
        # 如果沒有提取到內容，嘗試備用方法
        if not result or not result.get('content'):
            # 備用提取方法
            try:
                content_element = driver.find_element(By.CSS_SELECTOR, 'div[dir="auto"]')
                result = {
                    'url': url,
                    'content': content_element.text if content_element else '',
                    'user': '',
                    'time': '',
                    'platform': 'threads',
                    'title': '',
                    'likes': 0,
                    'comments': 0,
                    'shares': 0
                }
            except:
                result = {
                    'url': url,
                    'content': '',
                    'user': '',
                    'time': '',
                    'platform': 'threads',
                    'title': '',
                    'likes': 0,
                    'comments': 0,
                    'shares': 0
                }
        
        return result
        
    except Exception as e:
        print(f"❌ 提取貼文內容失敗: {e}")
        return None

def main():
    """主函數 - 測試不登入多執行緒爬取"""
    
    # 測試立委名單
    test_legislators = [
        "徐巧芯",
        "王鴻薇", 
        "羅智強",
        "江啟臣",
        "洪孟楷"
    ]
    
    output_dir = "threads_output_no_login"
    
    print("=" * 60)
    print("Threads爬蟲不登入版本測試")
    print("=" * 60)
    
    try:
        # 使用不登入多執行緒爬取
        results = crawl_threads_without_login(
            legislator_names=test_legislators,
            output_dir=output_dir,
            num_threads=6
        )
        
        print(f"\n✅ 爬取完成！")
        print(f"輸出目錄: {output_dir}")
        
        return results
        
    except Exception as e:
        print(f"❌ 爬取失敗: {e}")
        import traceback
        traceback.print_exc()
        return {}

if __name__ == "__main__":
    main()
