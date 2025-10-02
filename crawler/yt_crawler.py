import os
import json
import time
import threading
import re
import random
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.common.action_chains import ActionChains
import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from json_utils import append_json_data, read_json_file, append_href_data, append_crawler_data, append_href_data_with_metadata

def initialize_driver(headless=True, retries=3):
    """
    建立Chrome瀏覽器驅動，支援headless模式與自動重試
    
    參數:
        headless: 是否使用無頭模式 (預設為True)
        retries: 重試次數 (預設為3次)
        
    返回:
        webdriver: Chrome瀏覽器驅動實例
    """
    # 隨機User-Agent列表，避免被識別為機器人
    user_agents = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/121.0",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/120.0",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15"
    ]
    
    for attempt in range(retries):
        try:
            chrome_options = Options()
            
            # 設定 headless 模式
            if headless:
                chrome_options.add_argument("--headless=new")  # 使用新版 headless 模式
                print("使用headless模式")
            else:
                print("使用非headless模式 (可見瀏覽器)")
            
            # 🔇 强化静音设置
            chrome_options.add_argument("--mute-audio")              # 静音所有音频
            chrome_options.add_argument("--disable-audio")          # 禁用音频系统
            chrome_options.add_argument("--disable-audio-output")   # 禁用音频输出
            chrome_options.add_argument("--disable-sound")          # 禁用声音
            chrome_options.add_argument("--autoplay-policy=no-user-gesture-required")  # 禁用自动播放
            
            # 基本設定
            chrome_options.add_argument('--ignore-certificate-errors')
            chrome_options.add_argument('--ignore-ssl-errors')
            chrome_options.add_argument("--no-sandbox")
            chrome_options.add_argument("--disable-dev-shm-usage")
            chrome_options.add_argument("--disable-gpu")  # 避免 GPU 相關問題
            chrome_options.add_argument("--disable-extensions")
            chrome_options.add_argument("--disable-infobars")
            chrome_options.add_argument("--disable-notifications")
            chrome_options.add_argument("--disable-background-timer-throttling")
            
            # 新增：反爬蟲設定
            chrome_options.add_argument("--disable-web-security")
            chrome_options.add_argument("--disable-features=site-per-process")
            chrome_options.add_argument("--disable-site-isolation-trials")
            chrome_options.add_argument("--disable-features=VizDisplayCompositor")
            chrome_options.add_argument("--disable-features=TranslateUI")
            chrome_options.add_argument("--disable-features=BlinkGenPropertyTrees")
            chrome_options.add_argument("--disable-features=SkiaRenderer")
            chrome_options.add_argument("--disable-features=UseChromeOSDirectVideoDecoder")
            chrome_options.add_argument("--disable-features=VaapiVideoDecoder")
            chrome_options.add_argument("--disable-features=VaapiVideoEncoder")
            chrome_options.add_argument("--disable-features=VaapiVideoDecode")
            chrome_options.add_argument("--disable-features=VaapiVideoEncode")
            
            # 新增：解決渲染器問題
            chrome_options.add_argument("--disable-renderer-backgrounding")
            chrome_options.add_argument("--disable-background-timer-throttling")
            chrome_options.add_argument("--disable-backgrounding-occluded-windows")
            
            # 新增：記憶體管理
            chrome_options.add_argument("--memory-pressure-off")
            chrome_options.add_argument("--max_old_space_size=2048")  # 減少記憶體使用
            chrome_options.add_argument("--js-flags=--max-old-space-size=2048")
            
            # 新增：網路設定
            chrome_options.add_argument("--disable-web-security")
            chrome_options.add_argument("--allow-running-insecure-content")
            
            # 為每個瀏覽器實例分配不同的調試端口，避免衝突
            import random
            debug_port = random.randint(9000, 19000)
            chrome_options.add_argument(f"--remote-debugging-port={debug_port}")
            
            # 隨機選擇User-Agent
            selected_user_agent = random.choice(user_agents)
            chrome_options.add_argument(f"user-agent={selected_user_agent}")
            chrome_options.add_argument("--window-size=1920,1080")
            chrome_options.add_argument("--start-maximized")  # 啟動時最大化
            chrome_options.add_argument("--log-level=3")
            
            # 🔇 媒体和自动播放控制
            chrome_options.add_argument("--disable-background-media")
            chrome_options.add_argument("--disable-media-stream")
            chrome_options.add_argument("--disable-plugins")
            chrome_options.add_argument("--disable-flash")
            
            # 添加性能優化選項
            chrome_options.add_argument("--disable-default-apps")
            chrome_options.add_argument("--disable-popup-blocking")
            chrome_options.add_argument("--disable-sync")
            chrome_options.add_argument("--disable-translate")
            
            # 添加 webdriver 管理相關選項
            chrome_options.add_argument("--disable-blink-features=AutomationControlled")
            chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
            chrome_options.add_experimental_option("useAutomationExtension", False)
            
            # 🔇 媒体策略设置 - 确保静音
            prefs = {
                "profile.default_content_setting_values.media_stream": 2,
                "profile.default_content_settings.popups": 0,
                "profile.managed_default_content_settings.images": 2,  # 不加载图片，节省带宽
                "profile.default_content_setting_values.notifications": 2,
                "profile.default_content_setting_values.geolocation": 2,
                "profile.default_content_setting_values.camera": 2,
                "profile.default_content_setting_values.microphone": 2,
                "profile.default_content_setting_values.plugins": 2,
                "profile.default_content_setting_values.protocol_handlers": 2,
                "profile.default_content_setting_values.ppapi_broker": 2,
                "profile.default_content_setting_values.automatic_downloads": 2,
                "profile.default_content_setting_values.mixed_script": 2,
                "profile.default_content_setting_values.media_stream_mic": 2,
                "profile.default_content_setting_values.media_stream_camera": 2,
                "profile.default_content_setting_values.protocol_handlers": 2,
                "profile.default_content_setting_values.midi_sysex": 2,
                "profile.default_content_setting_values.push_messaging": 2,
                "profile.default_content_setting_values.durable_storage": 2
            }
            chrome_options.add_experimental_option("prefs", prefs)
            
            # 使用 webdriver-manager 和 Service
            service = Service(ChromeDriverManager().install())
            driver = webdriver.Chrome(service=service, options=chrome_options)
            
            # 設置超時
            driver.set_page_load_timeout(30)
            driver.implicitly_wait(10)
            
            # 執行反檢測腳本
            driver.execute_script("""
                Object.defineProperty(navigator, 'webdriver', {
                    get: () => undefined,
                });
                
                // 移除webdriver屬性
                delete navigator.__proto__.webdriver;
                
                // 修改plugins
                Object.defineProperty(navigator, 'plugins', {
                    get: () => [1, 2, 3, 4, 5],
                });
                
                // 修改languages
                Object.defineProperty(navigator, 'languages', {
                    get: () => ['zh-CN', 'zh', 'en'],
                });
                
                // 修改permissions
                const originalQuery = window.navigator.permissions.query;
                window.navigator.permissions.query = (parameters) => (
                    parameters.name === 'notifications' ?
                        Promise.resolve({ state: Notification.permission }) :
                        originalQuery(parameters)
                );
            """)
            
            return driver
            
        except Exception as e:
            pass
            if attempt < retries - 1:
                time.sleep(3 * (attempt + 1))
            else:
                pass
                raise

def search_youtube_videos(name, output_dir=None, headless=True, cutoff_date=None, keywords=None):
    """
    搜尋 YouTube 影片並收集 URL，支援日期篩選和多關鍵字搜尋
    
    參數:
        name: 主要搜尋關鍵字
        output_dir: 輸出目錄
        headless: 是否使用無頭模式
        cutoff_date: 截止日期，只收集此日期之後的影片
        keywords: 額外的搜尋關鍵字列表
    """
    # 如果沒有指定輸出目錄，使用標準路徑
    if output_dir is None:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        output_dir = os.path.join(current_dir, 'href', 'youtube')
    
    os.makedirs(output_dir, exist_ok=True)
    driver = initialize_driver(headless)
    
    # 強制設置視窗大小
    if not headless:
        driver.maximize_window()
        driver.set_window_size(1920, 1080)

    
    driver.get("https://www.youtube.com/")
    time.sleep(3)
    
    # 準備搜尋關鍵字列表
    search_keywords = [name]
    if keywords:
        search_keywords.extend(keywords)
    
    
    # 搜尋第一個關鍵字
    search_box = driver.find_element(By.NAME, "search_query")
    search_box.clear()
    search_box.send_keys(name)
    search_box.send_keys(Keys.RETURN)
    time.sleep(5)
    
    # 處理日期篩選 - 嚴格按照指定日期
    if cutoff_date:
        if isinstance(cutoff_date, str):
            try:
                cutoff_date = datetime.strptime(cutoff_date, '%Y-%m-%d')

            except:
                cutoff_date = None
                print("⚠️ 日期格式錯誤，不進行日期篩選")

    else:
        print("📝 不進行日期篩選，收集所有影片")
    
    video_data = []
    processed_urls = set()
    last_new_url_time = time.time()
    max_scrolls = 5000  # 🔥 超級優化：500→5000 大幅增加滾動次數以收集更多影片
    max_wait_time = 120  # 🔥 超級優化：60→120 增加等待時間，確保載入完整

    counter = 0
    
    # 準備即時寫入href檔案
    filename = f"{output_dir}/{name}.json"  # 統一命名為立委.json
    
    # 超时控制
    timeout_start = time.time()
    max_total_time = 3600  # 🔥 超級優化：600→2400秒 (40分鐘超時)
    
    # 多關鍵字搜尋循環
    for keyword_index, current_keyword in enumerate(search_keywords):
        if keyword_index > 0:  # 不是第一個關鍵字，需要重新搜尋
            
            # 重新搜尋
            driver.get("https://www.youtube.com/")
            time.sleep(3)
            search_box = driver.find_element(By.NAME, "search_query")
            search_box.clear()
            search_box.send_keys(current_keyword)
            search_box.send_keys(Keys.RETURN)
            time.sleep(5)
            
            # 重置計數器
            counter = 0
            last_new_url_time = time.time()
        
        
        # 單個關鍵字的搜尋循環
        while counter <= max_scrolls:
            # 檢查總時間超時
            if time.time() - timeout_start > max_total_time:

                break
            
            try:
                # 滾動頁面載入更多影片 - 🔥 超级优化
                driver.execute_script("window.scrollBy(0, 1200)")  # 增加滚动距离：3000→1200
                time.sleep(1)  # 减少等待：2→1
                
                # 檢查是否有「沒有更多結果」的提示
                no_more_results = driver.find_elements(By.XPATH, "//span[contains(text(), '沒有更多結果') or contains(text(), 'No more results')]")
                if no_more_results:

                    break
                
                video_containers = driver.find_elements(By.CSS_SELECTOR, "ytd-video-renderer")
                new_url_found = False
                

                
                for container in video_containers:
                    try:
                        thumbnail = container.find_element(By.CSS_SELECTOR, "a#thumbnail")
                        url = thumbnail.get_attribute('href')
                        
                        # 獲取影片發布時間（重要：這裡要正確獲取）
                        # 嘗試多種時間元素選擇器 - 修復版本
                        time_elements = [
                            ".//span[contains(@class, 'style-scope ytd-video-meta-block')][2]",
                            ".//span[contains(@class, 'ytd-video-meta-block')][position()=last()]",
                            ".//div[@id='metadata-line']//span[2]",
                            ".//div[@id='metadata-line']//span[contains(text(), '前')]",
                            ".//span[contains(@class, 'style-scope') and contains(@class, 'ytd-video-meta-block')]",
                            ".//div[contains(@class, 'metadata-line')]//span[contains(text(), '前')]",
                            ".//yt-formatted-string[contains(text(), '前')]",
                            ".//span[contains(text(), '天前') or contains(text(), '小時前') or contains(text(), '分鐘前') or contains(text(), '個月前') or contains(text(), '年前')]"
                        ]
                        
                        upload_time = None
                        for i, selector in enumerate(time_elements):
                            try:
                                time_element = container.find_element(By.XPATH, selector)
                                potential_time = time_element.text.strip()

                                # 清理時間文字中的多餘空格（修復"16 小時前"問題）
                                potential_time = ' '.join(potential_time.split())

                                # 驗證是否為時間格式
                                if any(keyword in potential_time for keyword in ['前', '天', '小時', '分鐘', '秒', '個月', '年', '週', '星期']):
                                    upload_time = potential_time
                                    break
                            except Exception as e:
                                # 只在嘗試所有選擇器後才輸出錯誤
                                if i == len(time_elements) - 1:
                                    print(f"⚠️  所有時間元素選擇器都失敗")
                                continue
                        
                        if not upload_time:
                            upload_time = "Unknown"
                            actual_date = datetime.now().strftime('%Y-%m-%d')
                            # 只在找不到時間時才輸出警告
                            if counter % 10 == 0:  # 每10次才輸出一次，避免日誌過多
                                print(f"⚠️  未找到時間信息，使用當前日期: {actual_date}")
                        else:
                            actual_date = convert_relative_time(upload_time)
                            
                        if url and url not in processed_urls:
                            # 過濾掉 YouTube Shorts
                            if '/shorts/' in url:
                                continue
                            
                            # 日期篩選（在URL收集階段）- 修復邏輯，使用精確時間比較
                            if cutoff_date and upload_time != "Unknown":
                                try:
                                    # 獲取影片的精確時間（包含小時）
                                    video_datetime = convert_relative_time_to_datetime(upload_time)
                                    cutoff_date_only = cutoff_date.replace(hour=0, minute=0, second=0, microsecond=0)

                                  

                                except Exception as date_err:
                                    # 日期解析失敗，保留此影片

                                    pass
                                
                            processed_urls.add(url)
                            data_entry = {
                                'url': url,
                                'time': upload_time,
                                'date': actual_date,
                                'post_time': actual_date,  # 新增：用於快速篩選的標準化時間
                                'added_time': datetime.now().strftime('%Y-%m-%d')
                            }
                            video_data.append(data_entry)
                            new_url_found = True
                            last_new_url_time = time.time()
                            
                            # 即時寫入href檔案（每收集5個URL就append一次）
                            if len(video_data) % 5 == 0:
                                # 使用append模式寫入新收集的完整數據結構
                                current_batch = video_data[-5:] if len(video_data) >= 5 else video_data
                                append_href_data_with_metadata("youtube", name, current_batch)


                                
                    except Exception as e:
                        print(f"⚠️  處理影片容器時出錯: {e}")
                        continue
                    
                # 檢查是否需要繼續滾動
                if not new_url_found and (time.time() - last_new_url_time) > max_wait_time:

                    break
                
                counter += 1
                
                    
            except Exception as e:

                time.sleep(2)
        
    
    driver.quit()
    
    # 最終append所有剩餘數據（包含完整metadata）
    if video_data:
        append_href_data_with_metadata("youtube", name, video_data)
        
        # 輸出時間統計
        if video_data:
            dates = [entry['date'] for entry in video_data if entry['date'] != datetime.now().strftime('%Y-%m-%d')]
            if dates:
                print(f"📊 收集的影片日期範圍: {min(dates)} 到 {max(dates)}")
        
        return filename, video_data
    else:
        print(f"⚠️  未找到符合條件的影片URL，請檢查搜尋關鍵字或日期篩選條件")
        # 建立空檔案，避免後續處理錯誤
        empty_data = []
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(empty_data, f, ensure_ascii=False, indent=2)
        return filename, empty_data

def scroll_to_bottom_and_collect_buttons(driver):
    """🔥 使用現有的由新到舊邏輯：滾動到底部，只收集回覆按鈕"""
    last_comment_count = 0
    no_new_comments_count = 0
    max_no_new_comments = 3
    last_height = driver.execute_script("return document.documentElement.scrollHeight")
    

    try:
        # 先滾動到評論區域，確保元素可見（滾動到頁面高度的40%位置）
        driver.execute_script("window.scrollTo(0, document.documentElement.scrollHeight * 0.4);")
        time.sleep(3)
        
        # 等待評論排序按鈕出現
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.webdriver.support import expected_conditions as EC
        
        wait = WebDriverWait(driver, 10)
        comment_order = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, '#label.dropdown-trigger.style-scope.yt-dropdown-menu')))
        
        # 滾動到按鈕位置並點擊
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", comment_order)
        time.sleep(1)
        comment_order.click()
        time.sleep(2)
        
        # 點擊"由新到舊"選項
        comment_order_true = wait.until(EC.element_to_be_clickable((By.XPATH, '//tp-yt-paper-item[@role="option" and contains(.,"由新到舊")]')))
        comment_order_true.click()

        time.sleep(3)
    except Exception as e:
        print(f"⚠️ 設置評論排序失敗: {e}")
    
    # 2. 展開所有評論 - 修復版本
    try:
        # 等待展開按鈕出現
        wait = WebDriverWait(driver, 10)
        expand_button = wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="expand"]')))
        
        # 滾動到按鈕位置並點擊
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", expand_button)
        time.sleep(1)
        expand_button.click()

        time.sleep(2)
    except Exception as e:
        print(f"⚠️ 展開評論失敗: {e}")
    
    scroll_start_time = time.time()
    max_scroll_time = 120
    max_scroll_attempts = 5000
    scroll_attempts = 0
    
    
    while True:
        # 檢查超時
        if time.time() - scroll_start_time > max_scroll_time:

            break
            
        if scroll_attempts >= max_scroll_attempts:

            break
            
        try:
            driver.execute_script("window.scrollBy(0, 1200);")
            scroll_attempts += 1
            time.sleep(0.2)
            
            # 檢查評論數量
            comments = driver.find_elements(By.XPATH, '//*[@id="contents"]/ytd-comment-thread-renderer')
            current_comment_count = len(comments)
            
            if current_comment_count == last_comment_count:
                no_new_comments_count += 1
                if no_new_comments_count >= max_no_new_comments:
                    last_height = driver.execute_script("return document.documentElement.scrollHeight")
                    break
            else:
                no_new_comments_count = 0
                
            last_comment_count = current_comment_count
                
        except Exception as e:
            print(f"❌ 滾動過程中出錯: {e}")
            break
    
    # 滾動完成後，只收集回覆按鈕

    all_buttons = collect_reply_buttons_only(driver)
    button_positions = {}
    
    for i, button in enumerate(all_buttons):
        try:
            location = button.location
            button_positions[i] = location
        except:
            button_positions[i] = {"x": 0, "y": 0}
    

    
    # 簡化的回覆抓取：先點擊所有按鈕，再提取回覆
    all_replies_data = {}
    
    try:
        # 第一步：點擊所有回覆按鈕
        for i, button in enumerate(all_buttons):
            try:
                # 滾動到按鈕位置
                driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", button)
                time.sleep(0.5)
                
                # 點擊按鈕
                driver.execute_script("arguments[0].click();", button)
                print(f"已點擊按鈕 {i+1}/{len(all_buttons)}")
                time.sleep(1)
                
            except Exception as e:
                print(f"按鈕 {i+1} 點擊失敗: {e}")
                continue
        
        # 第二步：等待所有回覆載入
        print("等待回覆載入完成...")
        time.sleep(3)
        
        # 第三步：從所有線程提取回覆
        threads = driver.find_elements(By.CSS_SELECTOR, 'ytd-comment-thread-renderer')
        for i, thread in enumerate(threads):
            try:
                replies_data = extract_replies_simple_and_stable(thread, driver, 10)
                if replies_data:
                    all_replies_data[f"thread_{i}"] = replies_data
                    print(f"線程 {i} 提取到 {len(replies_data)} 個回覆")
            except Exception as e:
                print(f"線程 {i} 回覆提取失敗: {e}")
                continue
                
    except Exception as e:
        print(f"回覆抓取過程失敗: {e}")
    
    return last_height, all_buttons, button_positions, all_replies_data

def collect_visible_buttons(driver):
    """收集當前可見的按鈕，避免重複"""
    button_selectors = [
        'button[aria-label*="則回覆"]',
        'button[aria-label*="回覆"]', 
        'button[aria-label*="replies"]',
        'button[aria-label*="顯示更多回覆"]',
        'button[aria-label*="顯示更多"]',
        'button[aria-label*="Show more replies"]',
        'button[aria-label*="Show more"]',
        'span[aria-label*="顯示完整內容"]',
        'button[aria-label*="顯示完整內容"]',
        'ytd-button-renderer button'
    ]
    
    visible_buttons = []
    seen_buttons = set()  # 使用集合避免重複
    
    for selector in button_selectors:
        try:
            buttons = driver.find_elements(By.CSS_SELECTOR, selector)
            for button in buttons:
                if button.is_displayed() and button.is_enabled():
                    # 使用按鈕的文本和位置作為唯一標識
                    try:
                        button_text = button.text.strip()
                        button_location = button.location
                        button_id = f"{button_text}_{button_location['x']}_{button_location['y']}"
                        
                        if button_id not in seen_buttons:
                            seen_buttons.add(button_id)
                            visible_buttons.append(button)
                    except:
                        # 如果無法獲取文本或位置，使用按鈕對象的id
                        button_id = id(button)
                        if button_id not in seen_buttons:
                            seen_buttons.add(button_id)
                            visible_buttons.append(button)
        except:
            continue
    
    return visible_buttons

def collect_reply_buttons_only(driver):
    """🔥 只收集真正的回覆按鈕，避免收集其他按鈕"""
    # 更精確的選擇器，只選擇包含數字的回覆按鈕
    reply_selectors = [
        'button[aria-label*="則回覆"]',  # 例如："3則回覆"
        'button[aria-label*="回覆"]',    # 例如："回覆"
        'button[aria-label*="replies"]'  # 例如："3 replies"
    ]
    
    reply_buttons = []
    seen_buttons = set()
    
    for selector in reply_selectors:
        try:
            buttons = driver.find_elements(By.CSS_SELECTOR, selector)
            for button in buttons:
                if button.is_displayed() and button.is_enabled():
                    try:
                        # 獲取按鈕的 aria-label 屬性
                        aria_label = button.get_attribute('aria-label') or ''
                        button_text = button.text.strip()
                        
                        # 只收集包含數字的回覆按鈕（例如："3則回覆"）
                        if any(char.isdigit() for char in aria_label) and ('回覆' in aria_label or 'replies' in aria_label):
                            button_location = button.location
                            button_id = f"{aria_label}_{button_location['x']}_{button_location['y']}"
                            
                            if button_id not in seen_buttons:
                                seen_buttons.add(button_id)
                                reply_buttons.append(button)

                    except Exception as e:
                        print(f"⚠️ 處理按鈕時出錯: {e}")
                        continue
        except Exception as e:
            print(f"⚠️ 選擇器 {selector} 出錯: {e}")
            continue

    return reply_buttons

def get_buttons(driver):
    """🔥 優化版本：滾動到底部並收集按鈕"""
    last_height, all_buttons, button_positions, all_replies_data = scroll_to_bottom_and_collect_buttons(driver)
    return all_buttons, last_height, button_positions, all_replies_data  # 返回按鈕、頁面高度、按鈕位置和回覆資料

def click_buttons_optimized(driver, all_buttons, button_positions):
    """
    🔥 優化版本：按順序點擊預先收集的按鈕，並同時抓取回覆資料
    
    Args:
        driver: Selenium WebDriver 實例
        all_buttons: 預先收集的所有按鈕列表
        button_positions: 按鈕位置字典
        
    Returns:
        dict: 包含所有回覆資料的字典
    """

    clicked_count = 0
    max_click_time = 600  # 增加到10分鐘
    click_start_time = time.time()
    all_replies_data = {}  # 儲存所有回覆資料
    
    for i, button in enumerate(all_buttons):
        # 檢查超時
        if time.time() - click_start_time > max_click_time:
            break
        
        try:
            # 停止滾動
            driver.execute_script("window.scrollTo(0, document.documentElement.scrollTop);")
            time.sleep(0.5)
            
            # 滾動到按鈕位置
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", button)
            time.sleep(1.0)  # 等待按鈕穩定
            
            # 檢查按鈕是否仍然可見
            if not button.is_displayed() or not button.is_enabled():
                continue
            
            # 使用 JavaScript 點擊
            driver.execute_script("arguments[0].click();", button)
            clicked_count += 1
            
            # 等待回覆載入
            time.sleep(2)
            
            # 立即抓取該按鈕對應的回覆資料
            try:
                # 找到該按鈕所屬的評論線程
                parent_thread = button.find_element(By.XPATH, './ancestor::ytd-comment-thread-renderer')
                
                # 智能生成線程鍵 - 使用多維度特徵
                thread_key = generate_smart_thread_key(parent_thread, i)
                
                # 抓取該線程的回覆資料
                replies_data = extract_replies_from_thread_immediate(parent_thread, driver, max_replies=10)
                if replies_data:
                    all_replies_data[thread_key] = replies_data
                    
            except Exception as e:
                pass
            
            # 每點擊5個按鈕後檢查一次頁面高度變化
            if clicked_count % 5 == 0:
                new_height = driver.execute_script("return document.documentElement.scrollHeight")
            
        except Exception as e:
            continue
    
    return all_replies_data
    
    # 以下代碼已禁用，避免重複滾動
    while False:  # 禁用重複滾動邏輯
        # 🚨 檢查時間超時
        if time.time() - click_start_time > max_click_time:
            break
            
        loop_count += 1
        try:
            buttons, current_height, _ = get_buttons(driver)

            if len(buttons) == 0:
                break

            # 🔥 超级优化：限制点击按钮数量
            if clicked_buttons >= 15:  # 🔥 超级优化：30→15 (-50%)
                break

            # 判斷是否頁面滾動到底部或按鈕數量沒有變化
            if current_height == last_height:
                # 🔥 超级优化：减少确认滚动次数
                for _ in range(1):  # 🔥 超级优化：2→1 (-50%)
                    driver.execute_script("window.scrollBy(0, 1200);")  # 🔥 超级优化：800→1200 (+50%)
                    time.sleep(0.3)  # 🔥 超级优化：0.5→0.3 (-40%)
                new_height = driver.execute_script("return document.documentElement.scrollHeight")
                if new_height == current_height:
                    break
                else:
                    current_height = new_height
                    # 繼續處理

            # 比較目前按鈕數量與已計算的數量
            if len(buttons) <= clicked_buttons:
                break
            
            # 🔥 超级优化：如果已经点击了足够的按钮，也可以退出
            if clicked_buttons == total_buttons:  # 🔥 超级优化：8→5 (-37%)
                break
            
            clicked = False
            for i, button in enumerate(buttons):
                # 🚨 再次檢查超時
                if time.time() - click_start_time > max_click_time:
                    return
                    
                if i % 5 == 0:  # 🔥 超级优化：每隔3个→每隔5个 (+67%)
                    retry_count = 0
                    while retry_count < max_retries:
                        try:                    
                            # 先捲動到按鈕附近，確保它在視窗內
                            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", button)
                            time.sleep(0.2)  # 🔥 超级优化：0.3→0.2 (-33%)
                            
                            # 移動到按鈕並嘗試點擊
                            actions.move_to_element(button).perform()
                            time.sleep(0.2)  # 🔥 超级优化：0.3→0.2 (-33%)
                            
                            # 確保按鈕可點擊
                            wait.until(EC.element_to_be_clickable(button))
                            
                            # 嘗試用JavaScript點擊，這通常更可靠
                            driver.execute_script("arguments[0].click();", button)
                            clicked = True
                            clicked_buttons += 1
                            
                            # 給予頁面響應時間
                            time.sleep(0.5)  # 🔥 超级优化：0.8→0.5 (-37.5%)
                            break  # 成功點擊，跳出重試循環
                        except Exception as e:
                            retry_count += 1
                            # 短暫暫停後重試
                            time.sleep(0.3)  # 🔥 超级优化：0.5→0.3 (-40%)
                            
                            # 如果已經重試到最大次數，則嘗試下一個按鈕
                            if retry_count >= max_retries:
                                continue
                    
                    if clicked:
                        break  # 點擊一個按鈕後結束當前循環

            # 如果沒有成功點擊任何按鈕，嘗試滾動頁面並重新獲取按鈕
            if not clicked:
                driver.execute_script("window.scrollBy(0, 1200);")  # 🔥 超级优化：800→1200 (+50%)
                time.sleep(0.5)  # 🔥 超级优化：1→0.5 (-50%)
                # 再檢查一次是否有新的按鈕
                new_buttons, _ = get_buttons(driver)
                if len(new_buttons) <= len(buttons):
                    break
            
            last_height = current_height
            time.sleep(0.5)  # 🔥 超级优化：1→0.5 (-50%)
            
        except Exception as e:
            # 不中斷循環，繼續嘗試點擊其他按鈕
            time.sleep(0.5)  # 🔥 超级优化：1→0.5 (-50%)

        # 向下滾動，便於加載新內容
        driver.execute_script("window.scrollBy(0, 1200);")  # 🔥 超级优化：600→800 (+33%)
        time.sleep(0.5)
        

def convert_relative_time(relative_time):
    """
    將相對時間（如 '3 天前'、'直播時間：1 天前'）轉換為日期字符串（如 '2023-05-01'）
    支持多種格式，包括常見的中文相對時間表達
    
    Args:
        relative_time: 相對時間字符串
        
    Returns:
        日期字符串，格式為 YYYY-MM-DD
    """
    now = datetime.now()
    
    # 清理字符串，移除前綴如「直播時間：」、「首播：」等
    cleaned_time = relative_time.strip()
    if '：' in cleaned_time:
        cleaned_time = cleaned_time.split('：')[-1].strip()
    if ':' in cleaned_time:
        cleaned_time = cleaned_time.split(':')[-1].strip()
    
    try:
        # 處理各種時間格式，注意空格
        if " 天前" in cleaned_time:
            match = re.search(r'(\d+)\s*天前', cleaned_time)
            if match:
                days = int(match.group(1))
                actual_time = now - timedelta(days=days)
            else:
                actual_time = now
        elif " 小時前" in cleaned_time:
            match = re.search(r'(\d+)\s*小時前', cleaned_time)
            if match:
                hours = int(match.group(1))
                actual_time = now - timedelta(hours=hours)
            else:
                actual_time = now
        elif " 分鐘前" in cleaned_time:
            match = re.search(r'(\d+)\s*分鐘前', cleaned_time)
            if match:
                minutes = int(match.group(1))
                actual_time = now - timedelta(minutes=minutes)
            else:
                actual_time = now
        elif " 秒前" in cleaned_time:
            match = re.search(r'(\d+)\s*秒前', cleaned_time)
            if match:
                seconds = int(match.group(1))
                actual_time = now - timedelta(seconds=seconds)
            else:
                actual_time = now
        elif " 個月前" in cleaned_time:
            match = re.search(r'(\d+)\s*個月前', cleaned_time)
            if match:
                months = int(match.group(1))
                actual_time = now - timedelta(days=months*30)  # 粗略估計一個月為30天
            else:
                actual_time = now
        elif " 年前" in cleaned_time:
            match = re.search(r'(\d+)\s*年前', cleaned_time)
            if match:
                years = int(match.group(1))
                actual_time = now - timedelta(days=years*365)  # 粗略估計一年為365天
            else:
                actual_time = now
        elif " 週前" in cleaned_time:
            match = re.search(r'(\d+)\s*週前', cleaned_time)
            if match:
                weeks = int(match.group(1))
                actual_time = now - timedelta(weeks=weeks)
            else:
                actual_time = now
        elif " 星期前" in cleaned_time:
            match = re.search(r'(\d+)\s*星期前', cleaned_time)
            if match:
                weeks = int(match.group(1))
                actual_time = now - timedelta(weeks=weeks)
            else:
                actual_time = now
        else:
            # 如果無法解析，返回當前時間
            actual_time = now
            
    except Exception as e:
        actual_time = now
    
    return actual_time.strftime('%Y-%m-%d')

def convert_relative_time_to_datetime(relative_time):
    """
    將相對時間轉換為精確的datetime對象（包含小時信息）

    Args:
        relative_time: 相對時間字符串

    Returns:
        datetime對象
    """
    now = datetime.now()

    # 清理字符串，移除前綴如「直播時間：」、「首播：」等
    cleaned_time = relative_time.strip()
    if '：' in cleaned_time:
        cleaned_time = cleaned_time.split('：')[-1].strip()
    if ':' in cleaned_time:
        cleaned_time = cleaned_time.split(':')[-1].strip()

    try:
        # 處理各種時間格式，注意空格
        if " 天前" in cleaned_time:
            match = re.search(r'(\d+)\s*天前', cleaned_time)
            if match:
                days = int(match.group(1))
                actual_time = now - timedelta(days=days)
            else:
                actual_time = now
        elif " 小時前" in cleaned_time:
            match = re.search(r'(\d+)\s*小時前', cleaned_time)
            if match:
                hours = int(match.group(1))
                actual_time = now - timedelta(hours=hours)
            else:
                actual_time = now
        elif " 分鐘前" in cleaned_time:
            match = re.search(r'(\d+)\s*分鐘前', cleaned_time)
            if match:
                minutes = int(match.group(1))
                actual_time = now - timedelta(minutes=minutes)
            else:
                actual_time = now
        elif " 秒前" in cleaned_time:
            match = re.search(r'(\d+)\s*秒前', cleaned_time)
            if match:
                seconds = int(match.group(1))
                actual_time = now - timedelta(seconds=seconds)
            else:
                actual_time = now
        elif " 個月前" in cleaned_time:
            match = re.search(r'(\d+)\s*個月前', cleaned_time)
            if match:
                months = int(match.group(1))
                actual_time = now - timedelta(days=months * 30)  # 近似計算
            else:
                actual_time = now
        elif " 年前" in cleaned_time:
            match = re.search(r'(\d+)\s*年前', cleaned_time)
            if match:
                years = int(match.group(1))
                actual_time = now - timedelta(days=years * 365)  # 近似計算
            else:
                actual_time = now
        elif " 週前" in cleaned_time:
            match = re.search(r'(\d+)\s*週前', cleaned_time)
            if match:
                weeks = int(match.group(1))
                actual_time = now - timedelta(weeks=weeks)
            else:
                actual_time = now
        else:
            # 無法識別的格式，使用當前時間
            actual_time = now

    except Exception as e:
        print(f"❌ 解析時間時出錯: {relative_time} -> {e}，使用當前時間")
        actual_time = now

    return actual_time

def crawl_youtube_comments(name, headless=True, num_threads=4, last_crawled_time=None):
    """
    爬取 YouTube 評論，支援日期篩選
    
    參數:
        name: 要搜尋的關鍵字
        headless: 是否使用無界面模式
        num_threads: 執行緒數量
        last_crawled_time: 上次爬取的時間點 (datetime 物件或字串)，如果提供，只爬取此時間後的影片
    """
    # 處理 last_crawled_time 參數
    cutoff_date = None
    if last_crawled_time:
        if isinstance(last_crawled_time, str):
            try:
                # 嘗試多種常見的日期格式
                for date_format in ['%Y-%m-%d', '%Y/%m/%d', '%m/%d/%Y', '%d/%m/%Y', '%Y%m%d']:
                    try:
                        cutoff_date = datetime.strptime(last_crawled_time, date_format)
                        break
                    except ValueError:
                        continue
                
                # 如果以上格式都不符合，嘗試 ISO 格式
                if cutoff_date is None:
                    cutoff_date = datetime.fromisoformat(last_crawled_time.replace('Z', '+00:00'))
            except Exception as e:
                print(f"無法解析日期格式: {last_crawled_time}，錯誤: {e}")
                print("將不使用日期篩選")
                cutoff_date = None
        elif isinstance(last_crawled_time, datetime):
            cutoff_date = last_crawled_time
            print(f"使用提供的 datetime 物件作為日期篩選: {cutoff_date.strftime('%Y-%m-%d')}")
    
    if cutoff_date:
        print(f"將篩選 {cutoff_date.strftime('%Y-%m-%d')} 之後的影片")
    else:
        print("未指定日期篩選，將爬取所有影片")
    
    url_json_file, url_data = search_youtube_videos(name, headless=headless)
    
    # 第二步：從爬取的 URL 數據中排除 shorts
    all_urls = [item["url"] for item in url_data if "/shorts/" not in item["url"]]
    
    # 第三步：如果已存在輸出文件，讀取以避免重複處理
    output_dir = './data/youtube'  # 統一資料夾結構
    os.makedirs(output_dir, exist_ok=True)
    output_file = f'{output_dir}/{name}.json'  # 統一命名為立委.json
    processed_video_urls = set()
    existing_videos_data = []
    
    if os.path.exists(output_file):
        try:
            with open(output_file, 'r', encoding='utf-8') as f:
                existing_videos_data = json.load(f)
                
            # 從現有數據中提取已處理的視頻信息
            for video_data in existing_videos_data:
                # 假設有一個字段存儲了原始URL，如果沒有可以修改此邏輯
                if 'video_url' in video_data:
                    processed_video_urls.add(video_data['video_url'])
                    
        except Exception as e:
            print(f"讀取現有數據時出錯: {e}")
    
    # 第四步：準備要爬取的 URL 列表
    to_crawl_urls = []
    for url in all_urls:
        # 跳過已處理的URL
        if url in processed_video_urls:
            continue
        
        # 如果有時間資訊，可以在這裡進行初步篩選
        # 由於 url_data 中的時間不一定準確，將在實際爬取時再做詳細篩選
        to_crawl_urls.append(url)
    
    
    # 如果沒有新影片需要爬取，直接返回
    if not to_crawl_urls:
        return output_file
    
    # 第五步：設置多執行緒爬取影片
    all_videos_data = existing_videos_data.copy()
    all_videos_data_lock = threading.Lock()
    
    def process_video_url(url_list, thread_id):
        """處理一組YouTube URLs的工作執行緒函數"""
        
        # 嘗試建立瀏覽器，最多重試3次
        driver = None
        max_retries = 3
        for attempt in range(max_retries):
            try:
                driver = initialize_driver(headless)
                break
            except Exception as e:
                if attempt < max_retries - 1:
                    time.sleep(3 * (attempt + 1))  # 逐漸增加等待時間
                else:
                    print(f"執行緒 {thread_id} 無法建立瀏覽器，放棄執行")
            return
        
        try:
            for i, url in enumerate(url_list):
                try:
                    
                    # 使用重試機制載入頁面
                    page_load_success = False
                    for load_attempt in range(3):
                        try:
                            driver.get(url)
                            time.sleep(3)  # 減少等待時間：10→3秒
                            page_load_success = True
                            break
                        except Exception as load_e:
                            if load_attempt < 2:
                                time.sleep(2)
                                try:
                                    driver.get("about:blank")
                                    time.sleep(1)
                                except:
                                    pass
                            else:
                                continue
                    
                    if not page_load_success:
                        continue
                    
                    # 嘗試暫停影片播放
                    try:
                        video_element = driver.find_element(By.CSS_SELECTOR, 'video')
                        driver.execute_script("arguments[0].pause();", video_element)
                    except Exception as e:
                        print(f"執行緒 {thread_id}: 無法暫停影片: {e}")
                    
                    # 快速滾動頁面以確保加載留言
                    driver.execute_script("window.scrollBy(0, 450);")
                    time.sleep(5)  # 減少等待時間：5→2秒

                    
                    # 獲取影片標題
                    try:
                        # 使用多個備用選擇器
                        title_selectors = [
                            'h1.ytd-video-primary-info-renderer',
                            '#title.style-scope.ytd-watch-metadata',
                            'h1.ytd-video-primary-info-renderer-title',
                            'h1.ytd-video-primary-info-renderer h1'
                        ]
                        
                        video_title = None
                        for selector in title_selectors:
                            try:
                                title_element = WebDriverWait(driver, 5).until(
                                    EC.presence_of_element_located((By.CSS_SELECTOR, selector))
                                )
                                video_title = title_element.text.strip()
                                if video_title:
                                    break
                            except Exception:
                                continue
                    except Exception as e:
                        continue
                    
                    # 獲取觀看次數
                    try:
                        parent_element = driver.find_element(By.CSS_SELECTOR, 'div#leading-section')
                        child_elements = parent_element.find_elements(By.CSS_SELECTOR, 'span.style-scope.yt-formatted-string')
                        span_number = 1
                        for span in child_elements:
                            text = span.text.strip()
                            cleaned_text = text.replace(',', '').strip()
                            if cleaned_text.isdigit():
                                span_number = int(cleaned_text)
                    except Exception:
                        span_number = 1
                    
                    if span_number < 1:
                        continue
                    
                    # 設置評論排序為最新
                    try:
                        comment_order = driver.find_element(By.CSS_SELECTOR, '#label.dropdown-trigger.style-scope.yt-dropdown-menu')
                        comment_order.click()
                        time.sleep(1)
                        comment_order_true = driver.find_element(By.XPATH, '//tp-yt-paper-item[@role="option" and contains(.,"由新到舊")]')
                        comment_order_true.click()
                    except NoSuchElementException:
                        pass
                    time.sleep(1)  # 減少等待時間：2→1秒
                    
                    # 展開所有評論
                    try:
                        expand_button = driver.find_element(By.XPATH, '//*[@id="expand"]')
                        expand_button.click()
                        time.sleep(1)  # 減少等待時間：2→1秒
                    except NoSuchElementException:
                        pass
                    
                    # 滾動載入更多評論
                    last_height = driver.execute_script("return document.body.scrollHeight")
                    scroll_attempts = 0
                    max_scroll_attempts = 5  # 減少滾動次數：10→5次
                    
                    while scroll_attempts < max_scroll_attempts:
                        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                        time.sleep(1)  # 減少等待時間：2→1秒
                        
                        new_height = driver.execute_script("return document.body.scrollHeight")
                        if new_height == last_height:
                            scroll_attempts += 1
                        else:
                            scroll_attempts = 0
                            last_height = new_height
                    
                    # 提取評論數據
                    try:
                        comment_threads = driver.find_elements(By.CSS_SELECTOR, 'ytd-comment-thread-renderer')
                        
                        video_comments = []
                        for thread in comment_threads:
                            try:
                                comment_data = extract_comment_data(thread, driver)
                                if comment_data:
                                    video_comments.append(comment_data)
                            except Exception as comment_e:
                                continue
                        
                        # 保存影片數據
                        if video_comments:
                            video_data = {
                                'video_url': url,
                                'video_title': video_title,
                                'view_count': span_number,
                                'comments': video_comments,
                                'comment_count': len(video_comments),
                                'crawl_time': datetime.now().isoformat()
                            }
                            
                            with all_videos_data_lock:
                                all_videos_data.append(video_data)
                            
                    except Exception as extract_e:
                            print(f"執行緒 {thread_id}: 提取評論數據時出錯: {extract_e}")
                    
                    # 添加隨機延遲，避免被限流
                    delay = random.uniform(1, 3)  # 減少延遲：2-5→1-3秒
                    time.sleep(delay)
                    
                except Exception as url_e:
                    print(f"執行緒 {thread_id}: 處理URL時出錯: {url_e}")
                    continue
                    
        except Exception as e:
            print(f"執行緒 {thread_id}: 執行緒執行時出錯: {e}")
        finally:
            if driver:
                try:
                    driver.quit()
                    print(f"執行緒 {thread_id}: 瀏覽器已關閉")
                except Exception as quit_e:
                    print(f"執行緒 {thread_id}: 關閉瀏覽器時出錯: {quit_e}")
    
    # 多執行緒分配
    
    # 動態調整執行緒數量，避免過度並行
    if len(to_crawl_urls) <= 5:
        actual_threads = 1  # 少量URL使用單執行緒
    elif len(to_crawl_urls) <= 20:
        actual_threads = min(2, num_threads)  # 中等數量使用2個執行緒
    else:
        actual_threads = min(3, num_threads)  # 大量URL使用3個執行緒
    
    
    # 分批處理URL，避免單個執行緒處理過多URL
    batch_size = max(1, len(to_crawl_urls) // actual_threads)
    url_batches = []
    
    for i in range(0, len(to_crawl_urls), batch_size):
        batch = to_crawl_urls[i:i + batch_size]
        url_batches.append(batch)
    
    
    # 使用ThreadPoolExecutor進行並行處理
    with ThreadPoolExecutor(max_workers=actual_threads) as executor:
        # 提交所有批次任務
        future_to_batch = {
            executor.submit(process_video_url, batch, i+1): i+1 
            for i, batch in enumerate(url_batches)
        }
        
        # 監控任務完成情況
        completed_tasks = 0
        total_tasks = len(future_to_batch)
        
        for future in as_completed(future_to_batch):
            batch_id = future_to_batch[future]
            completed_tasks += 1
            
            try:
                future.result()  # 獲取結果，如果有異常會在這裡拋出
            except Exception as e:
                print(f"❌ 批次 {batch_id}/{total_tasks} 失敗: {e}")
    
    
    # 保存最終結果
    if all_videos_data:
        try:
            with open(output_file, 'w', encoding='utf-8') as json_file:
                json.dump(all_videos_data, json_file, ensure_ascii=False, indent=4)
        except Exception as save_e:
            print(f"❌ 保存數據時出錯: {save_e}")
            return None
    else:
        print("⚠️ 沒有收集到任何評論數據")
    
    return output_file

def crawl_youtube_comments_with_pool(name, webdriver_pool, last_crawled_time=None, max_threads=3):
    """
    使用WebDriver池並行爬取YouTube評論 - 新增強制超時機制

    Args:
        name: 立委姓名
        webdriver_pool: WebDriver池對象
        last_crawled_time: 上次爬取時間（增量爬取用）
        max_threads: 最大線程數

    Returns:
        dict: 爬取結果統計
    """
    # 🚨 新增：整體超時機制
    overall_start_time = time.time()
    max_overall_time = 7200 # 最多處理30分鐘，避免卡住太久
    
    
    # 第一步：從檔案中讀取影片URLs
    current_dir = os.path.dirname(os.path.abspath(__file__))
    href_file = os.path.join(current_dir, 'href', 'youtube', f'{name}.json')

    if not os.path.exists(href_file):
        print(f"❌ 找不到 {name} 的YouTube URL檔案: {href_file}")
        return {'success': False, 'error': 'URL檔案不存在', 'count': 0}

    try:
        with open(href_file, 'r', encoding='utf-8') as f:
            video_urls = json.load(f)
    except Exception as e:
        print(f"❌ 讀取URL檔案失敗: {e}")
        return {'success': False, 'error': f'讀取URL檔案失敗: {e}', 'count': 0}

    if not video_urls:
        print("⚠️ 沒有可處理的影片URL")
        return {'success': False, 'error': '沒有可處理的影片URL', 'count': 0}

    # 🚨 檢查是否已經超時
    if time.time() - overall_start_time > max_overall_time:
        return {'success': False, 'error': '讀取URL階段超時', 'count': 0}

    # 第二步：使用線程池並行爬取
    all_comments = []
    successful_videos = 0

    def crawl_single_video(video_info):
        """爬取單個影片的評論 - 修復版本"""
        # 🚨 檢查單個影片處理超時
        video_start_time = time.time()
        max_video_time = 600  # 單個影片最多5分鐘，避免卡住
        
        # 🚨 檢查整體超時
        if time.time() - overall_start_time > max_overall_time:
            return []
        
        url = video_info.get('url') if isinstance(video_info, dict) else video_info

        try:
            # 🚨 使用正確的上下文管理器獲取WebDriver
            with webdriver_pool.get_driver() as driver:
                # 🚨 檢查影片處理超時
                if time.time() - video_start_time > max_video_time:
                    return []

                # 導航到影片頁面
                driver.get(url)
                time.sleep(5)  # 增加等待時間確保頁面完全載入

                # 🚨 再次檢查超時
                if time.time() - overall_start_time > max_overall_time:
                    return []

                # 嘗試暫停影片播放
                try:
                    video_element = driver.find_element(By.CSS_SELECTOR, 'video')
                    driver.execute_script("arguments[0].pause();", video_element)
                except Exception as e:
                    print(f"⚠️ 無法暫停影片: {e}")

                # 🚨 檢查超時後再滾動
                if time.time() - overall_start_time > max_overall_time:
                    return []

                # 滾動頁面以確保加載留言（加入超時保護）
                last_height, all_buttons, button_positions, all_replies_data = scroll_to_bottom_and_collect_buttons(driver)  # 優化版本

                # 🚨 檢查超時後再處理回覆資料
                if time.time() - overall_start_time > max_overall_time:
                    return []

                # 🚨 檢查超時後再爬取評論
                if time.time() - overall_start_time > max_overall_time:
                    return []

                # 爬取評論資料（加入超時保護）
                comments_data = []
                try:
                    # 🔥 修復：使用更準確的評論選擇器
                    comment_selectors = [
                        '//*[@id="contents"]/ytd-comment-thread-renderer',
                        'ytd-comment-thread-renderer',
                        '#contents ytd-comment-thread-renderer',
                        'ytd-comment-thread-renderer'
                    ]
                    
                    comment_threads = []
                    for selector in comment_selectors:
                        try:
                            if selector.startswith('//'):
                                comment_threads = driver.find_elements(By.XPATH, selector)
                            else:
                                comment_threads = driver.find_elements(By.CSS_SELECTOR, selector)
                            
                            if comment_threads:
                                break
                        except Exception as e:
                            print(f"⚠️ 選擇器 '{selector}' 失敗: {e}")
                            continue
                    
                    if not comment_threads:
                        print(f"⚠️ 所有評論選擇器都失敗，嘗試備用方法...")
                        # 備用方法：直接搜尋頁面中的評論元素
                        try:
                            comment_threads = driver.find_elements(By.TAG_NAME, 'ytd-comment-thread-renderer')
                            print(f"📊 備用方法找到 {len(comment_threads)} 個評論線程")
                        except Exception as e:
                            print(f"❌ 備用方法也失敗: {e}")
                    
                    # 🚨 處理所有評論，不限制數量
                    max_comments_to_process = len(comment_threads)  # 處理所有評論
                    
                    for i, thread in enumerate(comment_threads[:max_comments_to_process]):
                        # 🚨 處理每個評論時也檢查超時
                        if time.time() - overall_start_time > max_overall_time:
                            print(f"⏰ 評論處理中整體超時，停止處理")
                            break
                            
                        if time.time() - video_start_time > max_video_time:
                            print(f"⏰ 單個影片評論處理超時，停止處理")
                            break
                        
                        try:
                            # 提取評論數據
                            comment_data = extract_comment_data(thread, driver, all_replies_data)
                            if comment_data:
                                comments_data.append(comment_data)
                                
                        except Exception as e:
                            print(f"⚠️ 處理評論 {i+1} 時出錯: {e}")
                            continue
                        
                except Exception as e:
                    print(f"❌ 獲取評論時出錯: {e}")

                # 獲取影片資訊 - 🔥 修復：使用更準確的選擇器
                def safe_get_text(selectors, attribute=None, use_xpath=False):
                    """安全獲取元素文本，支援多個備用選擇器"""
                    if isinstance(selectors, str):
                        selectors = [selectors]
                    
                    for selector in selectors:
                        try:
                            if use_xpath:
                                element = driver.find_element(By.XPATH, selector)
                            else:
                                element = driver.find_element(By.CSS_SELECTOR, selector)
                            
                            if attribute:
                                result = element.get_attribute(attribute)
                            else:
                                result = element.text
                            
                            if result and result.strip():
                                return result.strip()
                        except Exception:
                            continue
                    
                    return "未知"

                # 🔥 修復：使用更準確的選擇器組合
                video_data = {
                    "影片網址": url,
                    "影片標題": safe_get_text([
                        'h1.ytd-video-primary-info-renderer',
                        '#title.style-scope.ytd-watch-metadata',
                        'h1.ytd-video-primary-info-renderer-title',
                        'h1.ytd-video-primary-info-renderer h1',
                        'h1.ytd-video-primary-info-renderer',
                        'h1.ytd-watch-metadata',
                        'h1.ytd-video-primary-info-renderer-title'
                    ]),
                    "頻道名稱": safe_get_text([
                        '#channel-name a',
                        '#channel-name',
                        'ytd-channel-name a',
                        'ytd-channel-name #text',
                        'ytd-channel-name',
                        '#owner-name a',
                        '#owner-name'
                    ]),
                    "發布時間": safe_get_text([
                        '//*[@id="info"]/span[3]',  # 精確XPath
                        '//*[@id="info"]/span[contains(text(), "前")]',  # 包含時間的span
                        '//*[@id="info"]/span[last()]',  # 最後一個span
                        '//*[@id="info"]/span[2]',  # 第二個span
                        '//*[@id="info"]/span[1]'   # 第一個span
                    ], use_xpath=True),
                    "觀看次數": safe_get_text([
                        '//*[@id="info"]/span[1]',  # 精確XPath
                        '//*[@id="info"]/span[contains(text(), "次觀看")]',  # 包含觀看次數的span
                        '//*[@id="info"]/span[contains(text(), "views")]',  # 英文版
                        '//*[@id="info"]/span[1]'   # 第一個span
                    ], use_xpath=True),
                    "按讚數": safe_get_text([
                        '//*[@id="top-level-buttons-computed"]/segmented-like-dislike-button-view-model/yt-smartimation/div/div/like-button-view-model/toggle-button-view-model/button-view-model/button/div[2]',  # 精確XPath
                        '//*[@id="top-level-buttons-computed"]//ytd-toggle-button-renderer[1]//div[2]',  # 簡化XPath
                        '//*[@id="top-level-buttons-computed"]//ytd-toggle-button-renderer[1]//span',  # 更簡化
                        '//*[@id="top-level-buttons-computed"]//ytd-toggle-button-renderer[1]//div[contains(@class, "style-scope")]'  # 最簡化
                    ], use_xpath=True),
                    "留言資料": comments_data,
                    "爬取時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                }

                processing_time = time.time() - video_start_time
                return [video_data]
                
        except Exception as e:
            print(f"❌ 爬取影片評論時出錯: {e}")
            import traceback
            traceback.print_exc()
            return []

    # 🚨 批次處理改為更小的批次，加入超時檢查

    # 批次處理，避免一次性提交太多任務
    batch_size = max(2, max_threads)  # 🚨 減小批次大小，避免資源競爭
    total_batches = (len(video_urls) + batch_size - 1) // batch_size

    for batch_idx in range(total_batches):
        # 🚨 每個批次開始前檢查整體超時
        if time.time() - overall_start_time > max_overall_time:
            break
            
        start_idx = batch_idx * batch_size
        end_idx = min(start_idx + batch_size, len(video_urls))
        batch_videos = video_urls[start_idx:end_idx]


        # 🚨 使用更小的超時設置
        batch_start_time = time.time()
        max_batch_time = 10800  # 每批最多30分鐘，給予充足處理時間
        
        with ThreadPoolExecutor(max_workers=max_threads) as executor:
            future_to_video = {
                executor.submit(crawl_single_video, video_info): video_info
                for video_info in batch_videos
            }

            for future in as_completed(future_to_video):
                # 🚨 檢查批次超時
                if time.time() - batch_start_time > max_batch_time:
                    break
                    
                if time.time() - overall_start_time > max_overall_time:
                    break

                video_info = future_to_video[future]
                try:
                    video_data_list = future.result()  # 🚨 單個任務最多5分鐘
                    if video_data_list:
                        # 🔥 立即保存每個影片的數據，而不是等所有影片爬完
                        append_success = append_crawler_data("youtube", name, video_data_list)

                        if append_success:
                            all_comments.extend(video_data_list)
                            successful_videos += 1
                            # 計算實際評論數量
                            total_comments = sum(len(video.get('留言資料', [])) for video in video_data_list)
                        else:
                            print(f"❌ 保存影片數據失敗")
                except Exception as e:
                    print(f"❌ 線程執行失敗: {e}")

        elapsed_time = time.time() - overall_start_time
        
        # 🚨 批次間檢查是否需要停止
        if time.time() - overall_start_time > max_overall_time:
            break

    # 第三步：返回最終結果
    total_elapsed = time.time() - overall_start_time

    # 返回統一格式
    current_dir = os.path.dirname(os.path.abspath(__file__))
    data_file = os.path.join(current_dir, 'data', 'youtube', f'{name}.json')

    if successful_videos > 0:
        return {
            'success': True,
            'data_file': data_file,
            'count': len(all_comments),
            'videos_processed': successful_videos,
            'total_videos': len(video_urls),
            'processing_time': total_elapsed
        }
    else:
        return {
            'success': False,
            'error': '沒有成功爬取任何影片',
            'count': 0,
            'processing_time': total_elapsed
        }

def find_best_thread_match(thread, main_user, main_comment, all_replies_data):
    """
    智能匹配線程 - 使用多維度特徵匹配算法
    
    Args:
        thread: 當前線程元素
        main_user: 主評論用戶名
        main_comment: 主評論內容
        all_replies_data: 所有預先抓取的回覆資料
        
    Returns:
        tuple: (最佳匹配的thread_key, 信心度) 或 None
    """
    if not all_replies_data:
        return None
    
    # 提取當前線程的特徵
    current_features = extract_thread_features(thread, main_user, main_comment)
    if not current_features:
        return None
    
    # 計算與所有存儲線程的相似度
    best_match = None
    best_score = 0.0
    
    for stored_key, stored_replies in all_replies_data.items():
        # 從存儲的鍵中提取特徵
        stored_features = parse_stored_key_features(stored_key)
        
        # 計算相似度分數
        similarity_score = calculate_similarity_score(current_features, stored_features)
        
        if similarity_score > best_score:
            best_score = similarity_score
            best_match = (stored_key, similarity_score)
    
    # 只返回信心度足夠高的匹配
    if best_score >= 0.6:  # 60% 信心度閾值
        return best_match
    else:
        return None

def extract_thread_features(thread, main_user, main_comment):
    """提取線程特徵"""
    features = {}
    
    try:
        # 特徵1: 用戶名
        features['username'] = main_user.strip() if main_user else ""
        
        # 特徵2: 評論內容特徵
        if main_comment:
            features['content_length'] = len(main_comment)
            features['content_preview'] = main_comment[:30].replace('\n', ' ').replace('\r', ' ').strip()
            features['content_words'] = len(main_comment.split())
        else:
            features['content_length'] = 0
            features['content_preview'] = ""
            features['content_words'] = 0
        
        # 特徵3: 從DOM元素提取更多信息
        try:
            # 嘗試獲取時間信息
            time_element = thread.find_element(By.CSS_SELECTOR, '#header #time, #time, .published-time-text')
            features['time_text'] = time_element.text.strip() if time_element.text.strip() else ""
        except:
            features['time_text'] = ""
        
        # 特徵4: 按讚數
        try:
            likes_element = thread.find_element(By.CSS_SELECTOR, '#vote-count-middle, .like-button-renderer, [aria-label*="讚"]')
            likes_text = likes_element.text.strip() if likes_element.text.strip() else "0"
            features['likes'] = extract_number_from_text(likes_text)
        except:
            features['likes'] = 0
        
        return features
        
    except Exception as e:
        return None

def parse_stored_key_features(stored_key):
    """從存儲的鍵中解析特徵"""
    features = {}
    
    # 解析不同類型的鍵
    if stored_key.startswith('content_'):
        # content_開頭的鍵
        content_part = stored_key[8:]  # 移除 'content_' 前綴
        features['content_preview'] = content_part
        features['content_length'] = len(content_part)
        features['username'] = ""
    elif stored_key.startswith('thread_'):
        # thread_開頭的鍵（數字索引）
        features['username'] = ""
        features['content_preview'] = ""
        features['content_length'] = 0
    else:
        # 用戶名鍵
        features['username'] = stored_key
        features['content_preview'] = ""
        features['content_length'] = 0
    
    return features

def calculate_similarity_score(features1, features2):
    """計算兩個特徵集合的相似度分數"""
    if not features1 or not features2:
        return 0.0
    
    score = 0.0
    total_weight = 0.0
    
    # 用戶名匹配 (權重: 0.4)
    if features1.get('username') and features2.get('username'):
        if features1['username'] == features2['username']:
            score += 0.4
        elif features1['username'] in features2['username'] or features2['username'] in features1['username']:
            score += 0.2  # 部分匹配
        total_weight += 0.4
    
    # 內容預覽匹配 (權重: 0.3)
    if features1.get('content_preview') and features2.get('content_preview'):
        content1 = features1['content_preview'].lower()
        content2 = features2['content_preview'].lower()
        
        if content1 == content2:
            score += 0.3
        elif content1 in content2 or content2 in content1:
            score += 0.15  # 部分匹配
        total_weight += 0.3
    
    # 內容長度相似度 (權重: 0.2)
    if features1.get('content_length') and features2.get('content_length'):
        len1 = features1['content_length']
        len2 = features2['content_length']
        
        if len1 > 0 and len2 > 0:
            length_similarity = 1.0 - abs(len1 - len2) / max(len1, len2)
            score += 0.2 * length_similarity
        total_weight += 0.2
    
    # 按讚數相似度 (權重: 0.1)
    if features1.get('likes') and features2.get('likes'):
        likes1 = features1['likes']
        likes2 = features2['likes']
        
        if likes1 > 0 and likes2 > 0:
            likes_similarity = 1.0 - abs(likes1 - likes2) / max(likes1, likes2)
            score += 0.1 * likes_similarity
        total_weight += 0.1
    
    # 正規化分數
    if total_weight > 0:
        return score / total_weight
    else:
        return 0.0

def extract_number_from_text(text):
    """從文本中提取數字"""
    import re
    numbers = re.findall(r'\d+', text)
    return int(numbers[0]) if numbers else 0

def generate_smart_thread_key(thread_element, index):
    """
    智能生成線程鍵 - 使用多維度特徵創建唯一且可匹配的鍵
    
    Args:
        thread_element: 線程DOM元素
        index: 按鈕索引
        
    Returns:
        str: 智能生成的線程鍵
    """
    features = []
    
    try:
        # 特徵1: 用戶名 (最高優先級)
        try:
            user_element = thread_element.find_element(By.CSS_SELECTOR, '#header-author h3, #header-author a, #header-author span')
            username = user_element.text.strip()
            if username:
                features.append(f"user_{username}")
        except:
            pass
        
        # 特徵2: 評論內容特徵
        try:
            content_element = thread_element.find_element(By.CSS_SELECTOR, '#content-text, #content')
            content_text = content_element.text.strip()
            if content_text:
                # 使用內容的hash值避免過長的鍵
                content_hash = hash(content_text[:50]) % 10000
                features.append(f"content_{content_hash}")
        except:
            pass
        
        # 特徵3: 按讚數
        try:
            likes_element = thread_element.find_element(By.CSS_SELECTOR, '#vote-count-middle, .like-button-renderer, [aria-label*="讚"]')
            likes_text = likes_element.text.strip()
            if likes_text:
                likes_num = extract_number_from_text(likes_text)
                if likes_num > 0:
                    features.append(f"likes_{likes_num}")
        except:
            pass
        
        # 特徵4: 時間特徵
        try:
            time_element = thread_element.find_element(By.CSS_SELECTOR, '#header #time, #time, .published-time-text')
            time_text = time_element.text.strip()
            if time_text:
                # 使用時間的hash值
                time_hash = hash(time_text) % 1000
                features.append(f"time_{time_hash}")
        except:
            pass
        
        # 組合特徵創建鍵
        if features:
            # 按優先級排序：用戶名 > 內容 > 按讚數 > 時間
            priority_order = ['user_', 'content_', 'likes_', 'time_']
            sorted_features = []
            
            for prefix in priority_order:
                for feature in features:
                    if feature.startswith(prefix):
                        sorted_features.append(feature)
                        break
            
            # 添加其他特徵
            for feature in features:
                if not any(feature.startswith(p) for p in priority_order):
                    sorted_features.append(feature)
            
            thread_key = "_".join(sorted_features[:3])  # 最多使用3個特徵
            return thread_key
        else:
            # 如果無法提取任何特徵，使用索引
            return f"thread_{index}"
            
    except Exception as e:
        print(f"⚠️ 生成智能鍵失敗: {e}")
        return f"thread_{index}"

def extract_replies_simple_and_stable(thread, driver, max_replies=10):
    """
    簡單且穩定的回覆提取方法
    不依賴複雜的匹配系統，直接從當前線程提取
    """
    replies_data = []
    try:
        # 等待回覆載入
        time.sleep(1)
        
        # 使用最簡單且穩定的選擇器
        reply_selectors = [
            'ytd-comment-replies-renderer ytd-comment-view-model',
            '#replies ytd-comment-view-model',
            'ytd-comment-replies-renderer ytd-comment-renderer',
            '#replies ytd-comment-renderer'
        ]
        
        reply_elements = []
        for selector in reply_selectors:
            try:
                elements = thread.find_elements(By.CSS_SELECTOR, selector)
                if elements:
                    reply_elements = elements
                    break
            except:
                continue
        
        if not reply_elements:
            return replies_data
        
        # 限制處理數量
        max_process = min(max_replies, len(reply_elements))
        
        for i, element in enumerate(reply_elements[:max_process]):
            try:
                reply_data = extract_single_reply_simple(element)
                if reply_data:
                    replies_data.append(reply_data)
            except Exception as e:
                print(f"回覆 {i+1} 提取失敗: {e}")
                continue
        
        return replies_data
        
    except Exception as e:
        print(f"回覆提取失敗: {e}")
        return replies_data

def extract_single_reply_simple(reply_element):
    """簡單提取單個回覆資料"""
    try:
        # 用戶名選擇器
        user_selectors = [
            '#header-author h3',
            '#header-author a',
            '#author-text',
            '.author-text'
        ]
        
        # 時間選擇器
        time_selectors = [
            '#published-time-text',
            '.published-time-text',
            '#time',
            '.time'
        ]
        
        # 內容選擇器
        content_selectors = [
            '#content-text',
            '.content-text',
            '#comment-text',
            '.comment-text'
        ]
        
        # 按讚數選擇器
        likes_selectors = [
            '#vote-count-middle',
            '.vote-count',
            '.like-count',
            '[aria-label*="讚"]'
        ]
        
        # 提取用戶名
        username = "未知用戶"
        for selector in user_selectors:
            try:
                element = reply_element.find_element(By.CSS_SELECTOR, selector)
                if element.text.strip():
                    username = element.text.strip()
                    break
            except:
                continue
        
        # 提取時間
        time_text = "未知時間"
        for selector in time_selectors:
            try:
                element = reply_element.find_element(By.CSS_SELECTOR, selector)
                if element.text.strip():
                    time_text = element.text.strip()
                    break
            except:
                continue
        
        # 提取內容
        content = "未知內容"
        for selector in content_selectors:
            try:
                element = reply_element.find_element(By.CSS_SELECTOR, selector)
                if element.text.strip():
                    content = element.text.strip()
                    break
            except:
                continue
        
        # 提取按讚數
        likes = "0"
        for selector in likes_selectors:
            try:
                element = reply_element.find_element(By.CSS_SELECTOR, selector)
                if element.text.strip():
                    likes = element.text.strip() or "0"
                    break
            except:
                continue
        
        return {
            '用戶名': username,
            '留言時間': time_text,
            '留言內容': content,
            '按讚數': likes
        }
        
    except Exception as e:
        print(f"單個回覆提取失敗: {e}")
        return None

def extract_comment_data(thread, driver, all_replies_data=None):
    """快速提取主評論數據 - 修復版本"""
    try:
        # 🔥 修復：使用多個備用選擇器
        user_selectors = [
            './/*[@id="header-author"]/h3',
            './/*[@id="header-author"]//a',
            './/*[@id="header-author"]//span',
            './/*[@id="author-text"]',
            './/*[@id="author-text"]//a',
            './/*[@id="author-text"]//span'
        ]
        
        time_selectors = [
            './/*[@id="published-time-text"]',
            './/*[@id="published-time-text"]//a',
            './/*[@id="published-time-text"]//span',
            './/*[contains(@class, "published-time-text")]',
            './/*[contains(@class, "time-text")]'
        ]
        
        comment_selectors = [
            './/*[@id="content-text"]/span',
            './/*[@id="content-text"]',
            './/*[@id="content-text"]//span',
            './/*[contains(@class, "content-text")]',
            './/*[contains(@class, "comment-text")]'
        ]
        
        likes_selectors = [
            './/*[@id="vote-count-middle"]',
            './/*[@id="vote-count-middle"]//span',
            './/*[contains(@class, "vote-count")]',
            './/*[contains(@class, "like-count")]'
        ]
        
        # 提取用戶名
        main_user = "未知用戶"
        for selector in user_selectors:
            try:
                element = thread.find_element(By.XPATH, selector)
                if element.text.strip():
                    main_user = element.text.strip()
                    break
            except:
                continue
        
        # 提取時間
        main_time = "未知時間"
        for selector in time_selectors:
            try:
                element = thread.find_element(By.XPATH, selector)
                if element.text.strip():
                    main_time = element.text.strip()
                    break
            except:
                continue
        
        # 提取評論內容
        main_comment = "未知內容"
        for selector in comment_selectors:
            try:
                element = thread.find_element(By.XPATH, selector)
                if element.text.strip():
                    main_comment = element.text.strip()
                    break
            except:
                continue
        
        # 提取按讚數
        main_likes = "0"
        for selector in likes_selectors:
            try:
                element = thread.find_element(By.XPATH, selector)
                if element.text.strip():
                    main_likes = element.text.strip() or "0"
                    break
            except:
                continue
        
        # 提取回覆資料 - 使用簡單且穩定的方法
        replies_data = []
        try:
            # 直接從當前線程提取回覆，不依賴預先收集的資料
            replies_data = extract_replies_simple_and_stable(thread, driver, 10)
        except Exception as e:
            print(f"回覆提取失敗: {e}")
            replies_data = []
        
        return {
            '主留言': {
                '用戶名': main_user,
                '留言時間': main_time,
                '留言內容': main_comment,
                '按讚數': main_likes
            },
            '回覆': replies_data
        }
    except Exception as e:
        return None

def extract_replies_from_thread_immediate(thread, driver, max_replies=10):
    """立即從特定線程提取回覆資料 - 優化版本"""
    replies_data = []
    try:
        # 使用最有效的選擇器找到回覆元素
        reply_selectors = [
            '#replies ytd-comment-view-model', # 最有效的選擇器
            'ytd-comment-replies-renderer ytd-comment-view-model',
            '#contents ytd-comment-view-model', # 針對新的HTML結構
            'ytd-comment-replies-renderer ytd-comment-renderer',
            '#replies ytd-comment-renderer',
            'ytd-comment-replies-renderer',
            '#replies .style-scope.ytd-comment-replies-renderer'
        ]
        
        reply_elements = []
        for selector in reply_selectors:
            try:
                reply_elements = thread.find_elements(By.CSS_SELECTOR, selector)
                if reply_elements:
                    break
            except Exception as e:
                print(f"⚠️ 回覆選擇器 '{selector}' 失敗: {e}")
                continue
        
        if not reply_elements:
            print("⚠️ 沒有找到回覆元素")
            return replies_data
        
        # 限制回覆數量
        max_process = min(max_replies, len(reply_elements))
        
        for i, element in enumerate(reply_elements[:max_process]):
            try:
                # 提取回覆數據
                reply_data = extract_single_reply_data_optimized(element)
                if reply_data:
                    replies_data.append(reply_data)
                else:
                    print(f"⚠️ 回覆 {i+1} 沒有有效數據，跳過")
                
            except Exception as e:
                print(f"⚠️ 提取回覆 {i+1} 失敗: {e}")
                continue
        
        return replies_data
        
    except Exception as e:
        print(f"⚠️ 提取回覆失敗: {e}")
        return replies_data

def extract_single_reply_data_optimized(element):
    """提取單個回覆的數據 - 優化版本"""
    try:
        # 基於實際 HTML 結構的選擇器（精確匹配）
        # 根據提供的HTML結構，回覆用戶名通常在 h3 標籤中
        reply_user_selectors = [
            './/h3[contains(@class, "style-scope") and contains(@class, "ytd-comment-view-model")]//a//span',
            './/h3[contains(@class, "style-scope") and contains(@class, "ytd-comment-view-model")]//span',
            './/h3[contains(@class, "style-scope") and contains(@class, "ytd-comment-view-model")]',
            './/*[@id="author-text"]//span[contains(@class, "style-scope")]',
            './/*[@id="author-text"]//a//span',
            './/*[@id="author-text"]',
            './/*[@id="header-author"]//span',
            './/*[@id="header-author"]//a',
            './/*[@id="header-author"]/h3'
        ]
        
        # 回覆內容通常在 yt-core-attributed-string 類的 span 中
        reply_comment_selectors = [
            './/span[contains(@class, "yt-core-attributed-string") and contains(@class, "yt-core-attributed-string--white-space-pre-wrap")]',
            './/*[@id="content-text"]//span[contains(@class, "yt-core-attributed-string")]',
            './/*[@id="content-text"]//span',
            './/*[@id="content-text"]',
            './/span[contains(@class, "yt-core-attributed-string")]'
        ]
        
        # 回覆時間通常在包含時間文本的 a 標籤中
        reply_time_selectors = [
            './/a[contains(@class, "yt-simple-endpoint") and contains(@class, "style-scope")]',
            './/*[@id="published-time-text"]//a[contains(@class, "yt-simple-endpoint")]',
            './/*[@id="published-time-text"]//a',
            './/*[@id="published-time-text"]',
            './/a[contains(@class, "yt-simple-endpoint")]'
        ]
        
        # 回覆按讚數通常在 vote-count-middle 類的 span 中
        reply_likes_selectors = [
            './/span[@id="vote-count-middle"]',
            './/*[@id="vote-count-middle"]',
            './/span[contains(@class, "vote-count")]',
            './/span[contains(@class, "style-scope") and contains(@class, "ytd-comment-engagement-bar")]'
        ]
        
        # 提取回覆用戶名
        reply_user = None
        for selector in reply_user_selectors:
            try:
                user_elements = element.find_elements(By.XPATH, selector)
                for user_element in user_elements:
                    if user_element.text.strip():
                        reply_user = user_element.text.strip()
                        break
                if reply_user:
                    break
            except:
                continue
        
        # 提取回覆內容
        reply_comment = None
        for selector in reply_comment_selectors:
            try:
                comment_elements = element.find_elements(By.XPATH, selector)
                for comment_element in comment_elements:
                    if comment_element.text.strip():
                        reply_comment = comment_element.text.strip()
                        break
                if reply_comment:
                    break
            except:
                continue
        
        # 提取回覆時間
        reply_time = None
        for selector in reply_time_selectors:
            try:
                time_elements = element.find_elements(By.XPATH, selector)
                for time_element in time_elements:
                    if time_element.text.strip():
                        reply_time = time_element.text.strip()
                        break
                if reply_time:
                    break
            except:
                continue
        
        # 提取回覆按讚數
        reply_likes = None
        for selector in reply_likes_selectors:
            try:
                likes_elements = element.find_elements(By.XPATH, selector)
                for likes_element in likes_elements:
                    if likes_element.text.strip():
                        reply_likes = likes_element.text.strip() or "0"
                        break
                if reply_likes:
                    break
            except:
                continue
        
        # 只有當至少有一個字段成功提取時才添加回覆
        if reply_user or reply_comment or reply_time or reply_likes:
            return {
                "回覆留言者": reply_user or "未知用戶",
                "回覆留言時間": reply_time or "未知時間",
                "回覆留言內容": reply_comment or "未知內容",
                "回覆留言按讚數": reply_likes or "0"
            }
        else:
            return None
            
    except Exception as e:
        print(f"⚠️ 提取單個回覆失敗: {e}")
        return None

def extract_replies_data(thread, driver, max_replies=10):
    """快速提取回覆評論數據，限制數量避免卡住 - 修復版本"""
    replies_data = []
    try:
        # 🔥 強力修復：使用多種方法展開回覆
        reply_button_selectors = [
            'button[aria-label*="則回覆"]',
            'button[aria-label*=" 則回覆"]',
            'button[aria-label*="顯示更多回覆"]',
        ]
        
        reply_expanded = False
        for selector in reply_button_selectors:
            try:
                reply_buttons = thread.find_elements(By.CSS_SELECTOR, selector)
                if reply_buttons:
                    for reply_button in reply_buttons:
                        try:
                            # 停止滾動
                            driver.execute_script("window.scrollTo(0, document.documentElement.scrollTop);")
                            time.sleep(0.5)
                            
                            # 滾動到按鈕
                            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", reply_button)
                            time.sleep(1.0)
                            
                            if reply_button.is_displayed() and reply_button.is_enabled():
                                # 使用 JavaScript 點擊
                                driver.execute_script("arguments[0].click();", reply_button)
                                time.sleep(3)  # 等待回覆載入
                                reply_expanded = True
                                break
                        except Exception as e:
                            print(f"⚠️ 點擊回覆按鈕失敗: {e}")
                            continue
                    if reply_expanded:
                        break
            except Exception as e:
                print(f"⚠️ 選擇器 {selector} 失敗: {e}")
                continue
        
        # 等待回覆載入
        if reply_expanded:
            time.sleep(2)
        
        # 🔥 修復：使用更精確的回覆選擇器（基於調試結果）
        reply_selectors = [
            '#replies .style-scope.ytd-comment-replies-renderer',  # 最有效的選擇器
            'ytd-comment-replies-renderer ytd-comment-renderer',
            '#replies ytd-comment-renderer',
            'ytd-comment-replies-renderer',
            'ytd-comment-replies-renderer ytd-comment-renderer'
        ]
        
        reply_elements = []
        for selector in reply_selectors:
            try:
                reply_elements = thread.find_elements(By.CSS_SELECTOR, selector)
                if reply_elements:
                    break
            except Exception as e:
                print(f"⚠️ 回覆選擇器 '{selector}' 失敗: {e}")
                continue
        
        # 如果沒有找到回覆元素，返回空列表
        if not reply_elements:
            print("⚠️ 沒有找到回覆元素，返回空列表")
            return replies_data
        
        # 限制回覆數量
        max_process = min(max_replies, len(reply_elements))
        
        for i, element in enumerate(reply_elements[:max_process]):
            try:
                # 🔥 修復：基於實際 HTML 結構的選擇器（精確匹配回覆元素）
                reply_user_selectors = [
                    './/span[contains(@class, "style-scope") and contains(@class, "ytd-comment-view-model") and contains(text(), "@")]',
                    './/*[@id="author-text"]//span[contains(@class, "style-scope")]',
                    './/*[@id="author-text"]//a//span',
                    './/*[@id="author-text"]',
                    './/*[@id="header-author"]//span',
                    './/*[@id="header-author"]//a',
                    './/*[@id="header-author"]/h3',
                    './/*[contains(@class, "author")]',
                    './/*[contains(@class, "user")]',
                    './/*[contains(@id, "author")]',
                    './/*[contains(@id, "user")]'
                ]
                
                reply_comment_selectors = [
                    './/span[contains(@class, "yt-core-attributed-string") and contains(@class, "yt-core-attributed-string--white-space-pre-wrap")]',
                    './/*[@id="content-text"]//span[contains(@class, "yt-core-attributed-string")]',
                    './/*[@id="content-text"]//span',
                    './/*[@id="content-text"]',
                    './/*[contains(@class, "content-text")]',
                    './/*[contains(@class, "content")]',
                    './/*[contains(@id, "content")]'
                ]
                
                reply_time_selectors = [
                    './/*[@id="published-time-text"]//a[contains(@class, "yt-simple-endpoint")]',
                    './/*[@id="published-time-text"]//a',
                    './/*[@id="published-time-text"]',
                    './/a[contains(@class, "yt-simple-endpoint") and contains(@class, "style-scope")]',
                    './/a[contains(@class, "yt-simple-endpoint")]',
                    './/*[contains(@class, "time-text")]',
                    './/*[contains(@class, "time")]',
                    './/*[contains(@id, "time")]'
                ]
                
                reply_likes_selectors = [
                    './/span[@id="vote-count-middle" and contains(@class, "style-scope") and contains(@class, "ytd-comment-engagement-bar")]',
                    './/span[@id="vote-count-middle"]',
                    './/*[@id="vote-count-middle"]',
                    './/*[contains(@class, "vote-count")]',
                    './/*[contains(@class, "like-count")]',
                    './/*[contains(@class, "like")]',
                    './/*[contains(@id, "vote")]',
                    './/*[contains(@id, "like")]'
                ]
                
                # 提取回覆用戶名
                reply_user = None
                for selector in reply_user_selectors:
                    try:
                        user_elements = element.find_elements(By.XPATH, selector)
                        for user_element in user_elements:
                            if user_element.text.strip():
                                reply_user = user_element.text.strip()
                                break
                        if reply_user:
                            break
                    except:
                        continue
                
                # 提取回覆內容
                reply_comment = None
                for selector in reply_comment_selectors:
                    try:
                        comment_elements = element.find_elements(By.XPATH, selector)
                        for comment_element in comment_elements:
                            if comment_element.text.strip():
                                reply_comment = comment_element.text.strip()
                                break
                        if reply_comment:
                            break
                    except:
                        continue
                
                # 提取回覆時間
                reply_time = None
                for selector in reply_time_selectors:
                    try:
                        time_elements = element.find_elements(By.XPATH, selector)
                        for time_element in time_elements:
                            if time_element.text.strip():
                                reply_time = time_element.text.strip()
                                break
                        if reply_time:
                            break
                    except:
                        continue
                
                # 提取回覆按讚數
                reply_likes = None
                for selector in reply_likes_selectors:
                    try:
                        likes_elements = element.find_elements(By.XPATH, selector)
                        for likes_element in likes_elements:
                            if likes_element.text.strip():
                                reply_likes = likes_element.text.strip() or "0"
                                break
                        if reply_likes:
                            break
                    except:
                        continue
                
                # 只有當至少有一個字段成功提取時才添加回覆
                if reply_user or reply_comment or reply_time or reply_likes:
                    replies_data.append({
                        "回覆留言者": reply_user or "未知用戶",
                        "回覆留言時間": reply_time or "未知時間",
                        "回覆留言內容": reply_comment or "未知內容",
                        "回覆留言按讚數": reply_likes or "0"
                    })
                else:
                    print(f"⚠️ 回覆 {i+1} 沒有有效數據，跳過")
                
            except Exception as e:
                print(f"⚠️ 提取回覆 {i+1} 失敗: {e}")
                continue
                
    except Exception as e:
        print(f"⚠️ 提取回覆評論失敗: {e}")
    
    return replies_data

if __name__ == '__main__':
    crawl_youtube_comments('葉元之',False ,4, '2025-06-29')