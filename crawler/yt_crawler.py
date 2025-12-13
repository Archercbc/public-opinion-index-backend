import os
import json
import time
import threading
import re
import random
import logging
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
from logging_config import get_logger

# 設置安全的日誌記錄器
logger = get_logger(__name__)


def cleanup_chrome_cache():
    """清理 Chrome 緩存和臨時文件"""
    try:
        import tempfile
        import shutil
        
        # 清理項目目錄中的 Chrome 緩存（包括所有線程目錄）
        current_dir = os.path.dirname(os.path.abspath(__file__))
        chrome_data_dir = os.path.join(current_dir, "chrome_data")
        chrome_cache_dir = os.path.join(current_dir, "chrome_cache")
        chrome_temp_dir = os.path.join(current_dir, "chrome_temp")
        
        for chrome_dir in [chrome_data_dir, chrome_cache_dir, chrome_temp_dir]:
            try:
                if os.path.exists(chrome_dir):
                    shutil.rmtree(chrome_dir, ignore_errors=True)
                    logger.info(f"🗑️ 已清理項目 Chrome 緩存: {chrome_dir}")
            except Exception as e:
                logger.warning(f"⚠️ 清理項目目錄失敗 {chrome_dir}: {e}")
        
        # 清理系統臨時目錄中的 Chrome 相關文件
        temp_dir = tempfile.gettempdir()
        chrome_dirs = []
        
        # 查找所有 chrome_pool_main_* 目錄和相關文件
        try:
            for item in os.listdir(temp_dir):
                if (item.startswith('chrome_pool_main_') or 
                    item.startswith('scoped_dir') or
                    item.startswith('chrome_') or
                    item.startswith('chromedriver_') or
                    'chrome' in item.lower()):
                    chrome_dirs.append(os.path.join(temp_dir, item))
        except Exception as e:
            logger.warning(f"⚠️ 無法列出臨時目錄: {e}")
        
        # 刪除找到的 Chrome 臨時目錄
        for chrome_dir in chrome_dirs:
            try:
                if os.path.exists(chrome_dir):
                    shutil.rmtree(chrome_dir, ignore_errors=True)
                    logger.info(f"🗑️ 已清理 Chrome 緩存目錄: {chrome_dir}")
            except Exception as e:
                logger.warning(f"⚠️ 清理目錄失敗 {chrome_dir}: {e}")
        
        # 清理用戶臨時目錄
        user_temp = os.path.join(os.path.expanduser("~"), "AppData", "Local", "Temp")
        if os.path.exists(user_temp):
            try:
                for item in os.listdir(user_temp):
                    if (item.startswith('chrome_pool_main_') or 
                        item.startswith('scoped_dir') or
                        item.startswith('chrome_') or
                        item.startswith('chromedriver_') or
                        'chrome' in item.lower()):
                        try:
                            chrome_path = os.path.join(user_temp, item)
                            if os.path.exists(chrome_path):
                                shutil.rmtree(chrome_path, ignore_errors=True)
                                logger.info(f"🗑️ 已清理用戶 Chrome 緩存: {chrome_path}")
                        except Exception as e:
                            logger.warning(f"⚠️ 清理用戶目錄失敗 {chrome_path}: {e}")
            except Exception as e:
                logger.warning(f"⚠️ 無法列出用戶臨時目錄: {e}")
                        
    except Exception as e:
        logger.warning(f"⚠️ 清理 Chrome 緩存時發生錯誤: {e}")

def safe_save_json(data, file_path, max_retries=3):
    """安全保存JSON文件，避免I/O錯誤 - 支持合併現有數據並去重"""
    for attempt in range(max_retries):
        try:
            # 先讀取現有數據
            existing_data = []
            if os.path.exists(file_path):
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        existing_data = json.load(f)
                    if not isinstance(existing_data, list):
                        existing_data = []
                except Exception as read_error:
                    # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                    try:
                        logger.warning(f"⚠️ 讀取現有數據失敗: {read_error}")
                    except (ValueError, OSError):
                        pass  # 忽略 I/O 錯誤
                    existing_data = []
            
            # 合併現有數據和新數據
            merged_data = existing_data + data
            
            # 去重：基於影片網址去重
            seen_urls = set()
            unique_data = []
            for item in merged_data:
                if isinstance(item, dict) and '影片網址' in item:
                    url = item['影片網址']
                    if url not in seen_urls:
                        seen_urls.add(url)
                        unique_data.append(item)
                else:
                    unique_data.append(item)
            
            # 創建臨時文件
            temp_file = f"{file_path}.tmp"
            with open(temp_file, 'w', encoding='utf-8') as f:
                json.dump(unique_data, f, ensure_ascii=False, indent=2)
            
            # 原子性替換
            if os.name == 'nt':  # Windows
                if os.path.exists(file_path):
                    os.remove(file_path)
                os.rename(temp_file, file_path)
            else:  # Unix/Linux
                os.rename(temp_file, file_path)
            
            return True
        except Exception as e:
            # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
            try:
                logger.warning(f"⚠️ 保存文件失敗 (嘗試 {attempt + 1}/{max_retries}): {e}")
            except (ValueError, OSError):
                pass  # 忽略 I/O 錯誤
            if attempt < max_retries - 1:
                time.sleep(0.1 * (attempt + 1))  # 遞增等待時間
            else:
                try:
                    logger.error(f"❌ 保存文件最終失敗: {file_path}")
                except (ValueError, OSError):
                    pass  # 忽略 I/O 錯誤
                return False

def initialize_driver(headless=True, retries=3):
    """建立Chrome瀏覽器驅動，支援headless模式與自動重試 - 簡化版本"""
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
                chrome_options.add_argument("--headless=new")
            
            # 隨機選擇 User-Agent
            chrome_options.add_argument(f"--user-agent={random.choice(user_agents)}")
            
            # 基本穩定性設定
            chrome_options.add_argument("--no-sandbox")
            chrome_options.add_argument("--disable-dev-shm-usage")
            chrome_options.add_argument("--disable-gpu")
            chrome_options.add_argument("--window-size=1920,1080")
            chrome_options.add_argument("--mute-audio")
            chrome_options.add_argument("--disable-blink-features=AutomationControlled")
            chrome_options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
            chrome_options.add_experimental_option('useAutomationExtension', False)
            
            # 禁用日誌
            chrome_options.add_argument("--log-level=3")
            chrome_options.add_argument("--silent")
            chrome_options.add_argument("--disable-logging")
            
            # 禁用不必要的功能
            chrome_options.add_argument("--disable-extensions")
            chrome_options.add_argument("--disable-plugins")
            chrome_options.add_argument("--disable-images")
            chrome_options.add_argument("--disable-web-security")
            chrome_options.add_argument("--disable-features=VizDisplayCompositor")
            
            # 禁用緩存和離線功能，減少檔案產生
            chrome_options.add_argument("--disable-application-cache")
            chrome_options.add_argument("--disable-cache")
            chrome_options.add_argument("--disable-offline-load-stale-cache")
            chrome_options.add_argument("--disk-cache-size=0")
            chrome_options.add_argument("--media-cache-size=0")
            
            # 禁用需要下載模型的功能
            chrome_options.add_argument("--disable-background-mode")
            chrome_options.add_argument("--disable-component-extensions-with-background-pages")
            chrome_options.add_argument("--disable-default-apps")
            chrome_options.add_argument("--disable-sync")
            chrome_options.add_argument("--disable-translate")
            chrome_options.add_argument("--disable-ipc-flooding-protection")
            
            # 關鍵：不設定 user-data-dir，讓 Chrome 使用系統預設
            # 這樣可以避免每個 driver 創建獨立的用戶數據目錄
            
            # 禁用圖片載入以提高速度
            prefs = {
                "profile.managed_default_content_settings.images": 2,
                "profile.default_content_setting_values.notifications": 2,
                "profile.managed_default_content_settings.media_stream": 2,
            }
            chrome_options.add_experimental_option("prefs", prefs)
            
            # 建立驅動
            service = Service(
                ChromeDriverManager().install(),
                log_output=os.devnull
            )
            
            driver = webdriver.Chrome(service=service, options=chrome_options)
            
            # 執行反檢測腳本
            driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            
            # 設定頁面載入超時（增加 timeout 以處理大量評論）
            driver.set_page_load_timeout(4800)  # 增加到 4800 秒（80 分鐘
            driver.implicitly_wait(10)
            driver.set_script_timeout(4800)  # JavaScript 執行超時：4800 秒
            
            logger.info(f"✅ 瀏覽器驅動建立成功 (嘗試 {attempt + 1}/{retries})")
            return driver
            
        except Exception as e:
            logger.error(f"❌ 瀏覽器驅動建立失敗 (嘗試 {attempt + 1}/{retries}): {e}")
            if attempt == retries - 1:
                raise e
            time.sleep(2)

def search_youtube_videos(name, output_dir=None, headless=True, cutoff_date=None, keywords=None):
    """搜尋YouTube影片並保存URLs"""
    import time
    start_time = time.time()
    
    if output_dir is None:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        output_dir = os.path.join(current_dir, "href", "youtube", "legislator")
    
    os.makedirs(output_dir, exist_ok=True)
    
    driver = None
    try:
        driver = initialize_driver(headless=headless)
        
        # 搜尋關鍵字
        search_terms = [name]
        if keywords:
            search_terms.extend(keywords)
        
        all_urls = []
        
        for search_term in search_terms:
            # print(f"🔍 搜尋: {search_term}")
            
            # 搜尋影片
            search_url = f"https://www.youtube.com/results?search_query={search_term}"
            driver.get(search_url)
            time.sleep(3)
            
            # 滾動載入更多影片 - 無限制滾動直到載入完所有影片
            last_height = driver.execute_script("return document.documentElement.scrollHeight")
            no_new_content_count = 0
            max_no_new_content = 15  # 連續5次沒有新內容才停止
            total_scrolls = 0
            
            while no_new_content_count < max_no_new_content:
                driver.execute_script("window.scrollTo(0, document.documentElement.scrollHeight);")
                time.sleep(3)
                total_scrolls += 1
                
                new_height = driver.execute_script("return document.documentElement.scrollHeight")
                if new_height == last_height:
                    no_new_content_count += 1
                   
                else:
                    no_new_content_count = 0  # 重置計數器

                last_height = new_height

            
            # 提取影片URLs和時間信息
            video_elements = driver.find_elements(By.CSS_SELECTOR, 'a#video-title')
            for element in video_elements:
                try:
                    url = element.get_attribute('href')
                    if url and 'watch?v=' in url and '/shorts/' not in url:  # 過濾 Shorts
                        # 嘗試獲取時間信息
                        time_text = ""
                        try:
                            # 方法1：尋找正確的時間元素：inline-metadata-item
                            time_elements = element.find_elements(By.XPATH, './ancestor::ytd-video-renderer//span[@class="inline-metadata-item style-scope ytd-video-meta-block"]')
                            for time_elem in time_elements:
                                text = time_elem.text.strip()
                                # 檢查是否包含時間相關文字（天前、小時前、分鐘前等）
                                if any(keyword in text for keyword in ['天前', '小時前', '分鐘前', '週前', '個月前', '年前', '天', '小時', '分鐘', '週', '月', '年']):
                                    time_text = text
                                    break
                            
                            # 方法2：如果方法1失敗，嘗試其他選擇器
                            if not time_text:
                                time_elements = element.find_elements(By.XPATH, './ancestor::ytd-video-renderer//span[contains(@class, "inline-metadata-item")]')
                                for time_elem in time_elements:
                                    text = time_elem.text.strip()
                                    if any(keyword in text for keyword in ['天前', '小時前', '分鐘前', '週前', '個月前', '年前', '天', '小時', '分鐘', '週', '月', '年']):
                                        time_text = text
                                    break
                            
                            if not time_text:
                                time_text = "未知時間"
                        except:
                            time_text = "未知時間"
                        
                        # 計算實際日期
                        if time_text != "未知時間":
                            datetime_obj = convert_relative_time_to_datetime(time_text)
                            actual_date = datetime_obj.strftime("%Y-%m-%d") if datetime_obj else datetime.now().strftime("%Y-%m-%d")
                        else:
                            actual_date = datetime.now().strftime("%Y-%m-%d")
                        
                        # 時間過濾：如果指定了截止日期，只保留截止日期之後的影片
                        # 注意：如果 cutoff_date 為 None，表示爬取所有天數（不過濾）
                        if cutoff_date:
                            if actual_date < cutoff_date:
                                continue  # 跳過過期的影片
                        # 如果 cutoff_date 為 None，保留所有影片（不過濾時間）
                        
                        # 創建與舊格式一致的資料結構
                        video_data = {
                            "url": url,
                            "time": time_text,
                            "date": actual_date
                        }
                        all_urls.append(video_data)
                except:
                                continue
                            
        # 去重並保存（基於URL去重，但保留所有搜尋關鍵字的結果）
        unique_urls = []
        seen_urls = set()
        for video_data in all_urls:
            # 提取純 URL（去除參數）進行去重
            url = video_data["url"]
            # 提取 video_id 作為唯一標識（更準確的去重）
            video_id = None
            if 'watch?v=' in url:
                try:
                    video_id = url.split('watch?v=')[1].split('&')[0]
                except:
                    video_id = url
            
            if video_id and video_id not in seen_urls:
                unique_urls.append(video_data)
                seen_urls.add(video_id)
            elif not video_id:
                # 如果無法提取 video_id，使用完整 URL
                if url not in seen_urls:
                    unique_urls.append(video_data)
                    seen_urls.add(url)
        
        logger.info(f"✅ 找到 {len(unique_urls)} 個唯一影片URL（使用 {len(search_terms)} 個關鍵字搜尋）")
        
        # 保存到檔案（追加模式，合併所有關鍵字的結果）
        filename = f"{output_dir}/{name}.json"
        
        # 讀取現有 URL（如果存在）
        existing_urls = []
        if os.path.exists(filename):
            try:
                with open(filename, 'r', encoding='utf-8') as f:
                    existing_data = json.load(f)
                    if isinstance(existing_data, list):
                        existing_urls = existing_data
            except:
                existing_urls = []
        
        # 合併現有 URL 和新 URL（基於 video_id 去重）
        merged_urls = []
        merged_video_ids = set()
        
        # 先加入現有 URL
        for item in existing_urls:
            if isinstance(item, dict):
                url = item.get("url", "")
            else:
                url = str(item)
            
            video_id = None
            if 'watch?v=' in url:
                try:
                    video_id = url.split('watch?v=')[1].split('&')[0]
                except:
                    video_id = url
            
            if video_id and video_id not in merged_video_ids:
                merged_urls.append(item)
                merged_video_ids.add(video_id)
        
        # 再加入新 URL
        for video_data in unique_urls:
            url = video_data.get("url", "")
            video_id = None
            if 'watch?v=' in url:
                try:
                    video_id = url.split('watch?v=')[1].split('&')[0]
                except:
                    video_id = url
            
            if video_id and video_id not in merged_video_ids:
                merged_urls.append(video_data)
                merged_video_ids.add(video_id)
        
        # 保存合併後的結果
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(merged_urls, f, ensure_ascii=False, indent=2)
        
        logger.info(f"✅ 已合併並保存 {len(merged_urls)} 個唯一影片URL到 {filename}")
        
        return filename, merged_urls
                                
    except Exception as e:
        # print(f"❌ 搜尋失敗: {e}")
        return None, []
    finally:
        if driver:
            driver.quit()

def scroll_to_bottom_and_collect_buttons(driver):
    """🔥 第一步：滾動到底部，設置評論排序，展開評論，並收集回覆按鈕"""
    last_comment_count = 0
    no_new_comments_count = 0
    max_no_new_comments = 20  # 增加：從 3 改為 8，確保真的沒有新評論才停止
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
        
        # 點擊"由新到舊"或"最新"選項
        try:
            # 優先嘗試同時匹配「由新到舊」或「最新」
            comment_order_true = wait.until(EC.element_to_be_clickable((By.XPATH, '//tp-yt-paper-item[@role="option" and (contains(.,"由新到舊") or contains(.,"最新"))]')))
            comment_order_true.click()
            time.sleep(3)
        except Exception as e1:
            # 如果失敗，嘗試分別查找「由新到舊」
            try:
                comment_order_true = wait.until(EC.element_to_be_clickable((By.XPATH, '//tp-yt-paper-item[@role="option" and contains(.,"由新到舊")]')))
                comment_order_true.click()
                time.sleep(3)
            except:
                # 如果還是失敗，嘗試查找「最新」
                try:
                    comment_order_true = wait.until(EC.element_to_be_clickable((By.XPATH, '//tp-yt-paper-item[@role="option" and contains(.,"最新")]')))
                    comment_order_true.click()
                    time.sleep(3)
                except Exception as e2:
                    logger.warning(f"⚠️ 無法找到「由新到舊」或「最新」選項: {e2}")
    except Exception as e:
        # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
        try:
            logger.warning(f"⚠️ 設置評論排序失敗: {e}")
        except (ValueError, OSError):
            pass  # 忽略 I/O 錯誤
    
    # 2. 展開所有評論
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
        # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
        try:
            logger.warning(f"⚠️ 展開評論失敗: {e}")
        except (ValueError, OSError):
            pass  # 忽略 I/O 錯誤
    
    scroll_start_time = time.time()
    scroll_attempts = 0
    
    logger.info("📜 開始滾動到底部載入所有評論（使用慢速滾動，無超時限制，請耐心等待）...")
    
    while True:
        # 不設置超時，只根據停止條件判斷
            
        try:
            # 獲取當前滾動位置和頁面高度（增加錯誤處理）
            try:
                current_scroll = driver.execute_script("return window.pageYOffset || document.documentElement.scrollTop;")
                current_height = driver.execute_script("return document.documentElement.scrollHeight;")
                window_height = driver.execute_script("return window.innerHeight;")
            except Exception as js_error:
                # 如果 JavaScript 執行超時，等待一下再重試
                logger.warning(f"⚠️ JavaScript 執行超時，等待 2 秒後重試...")
                time.sleep(2)
                try:
                    current_scroll = driver.execute_script("return window.pageYOffset || document.documentElement.scrollTop;")
                    current_height = driver.execute_script("return document.documentElement.scrollHeight;")
                    window_height = driver.execute_script("return window.innerHeight;")
                except:
                    # 如果還是失敗，跳過這次循環
                    scroll_attempts += 1
                    time.sleep(0.5)
                    continue
            
            # 滾動（優化：使用更小的滾動距離和更長的等待時間，確保穩定載入）
            scroll_distance = 300  # 更小的滾動距離：300px，更慢更穩定
            wait_time = 0.8  # 更長的等待時間：0.8 秒，確保內容完全載入
            
            # 根據滾動次數動態調整（前1000次更慢，之後稍微加快）
            if scroll_attempts < 1000:
                scroll_distance = 200  # 前1000次：200px
                wait_time = 1.0  # 前1000次：1.0 秒
            elif scroll_attempts < 5000:
                scroll_distance = 300  # 1000-5000次：300px
                wait_time = 0.8  # 1000-5000次：0.8 秒
            else:
                scroll_distance = 400  # 5000次以上：400px
                wait_time = 0.6  # 5000次以上：0.6 秒
            
            try:
                driver.execute_script(f"window.scrollBy(0, {scroll_distance});")
            except Exception as scroll_error:
                logger.warning(f"⚠️ 滾動失敗，等待 2 秒後重試...")
                time.sleep(2)
                try:
                    driver.execute_script(f"window.scrollBy(0, {scroll_distance});")
                except:
                    # 如果還是失敗，跳過這次循環
                    scroll_attempts += 1
                    time.sleep(1)
                    continue
            
            scroll_attempts += 1
            time.sleep(wait_time)  # 動態等待時間，確保內容完全載入
            
            # 檢查是否已經滾動到底部（增加錯誤處理）
            try:
                new_scroll = driver.execute_script("return window.pageYOffset || document.documentElement.scrollTop;")
                new_height = driver.execute_script("return document.documentElement.scrollHeight;")
            except Exception as js_error:
                # 如果 JavaScript 執行超時，使用上次的值
                new_scroll = current_scroll
                new_height = current_height
            
            # 檢查評論數量（增加錯誤處理和超時保護）
            try:
                comments = driver.find_elements(By.XPATH, '//*[@id="contents"]/ytd-comment-thread-renderer')
                current_comment_count = len(comments)
            except Exception as find_error:
                # 如果查找元素超時，使用上次的評論數量
                logger.warning(f"⚠️ 查找評論元素超時，使用上次的評論數量")
                current_comment_count = last_comment_count
            
            # 檢查是否真的到底部：滾動位置 + 視窗高度 >= 頁面高度 - 50px（更嚴格的容差）
            is_at_bottom = (new_scroll + window_height >= new_height - 50)
            
            # 檢查頁面高度是否還在增長（表示還有內容在載入）
            height_growing = (new_height > last_height)
            
            if current_comment_count == last_comment_count:
                no_new_comments_count += 1
                # 更嚴格的停止條件：連續沒有新評論 + 已到底部 + 頁面高度不再增長
                # 注意：不檢查滾動位置變化，因為 YouTube 會一直無窮往下滾動
                if (no_new_comments_count >= max_no_new_comments and 
                    is_at_bottom and 
                    not height_growing):
                    # 最後確認：再滾動幾次並檢查
                    logger.info(f"🔍 疑似到底部，進行最後確認（連續 {no_new_comments_count} 次沒有新評論）...")
                    confirmation_passed = 0
                    for confirm_attempt in range(5):
                        try:
                            driver.execute_script("window.scrollBy(0, 500);")
                            time.sleep(1)
                            confirm_scroll = driver.execute_script("return window.pageYOffset || document.documentElement.scrollTop;")
                            confirm_height = driver.execute_script("return document.documentElement.scrollHeight;")
                            confirm_comments = driver.find_elements(By.XPATH, '//*[@id="contents"]/ytd-comment-thread-renderer')
                            confirm_count = len(confirm_comments)
                            
                            if confirm_count > current_comment_count:
                                # 發現新評論，繼續滾動
                                logger.info(f"✅ 確認過程中發現新評論（{confirm_count} 個），繼續滾動...")
                                no_new_comments_count = 0
                                break
                            elif confirm_scroll + window_height >= confirm_height - 50:
                                confirmation_passed += 1
                        except:
                            pass
                    
                    # 如果5次確認都通過，才真正停止
                    if confirmation_passed >= 5:
                        logger.info(f"✅ 已滾動到底部，連續 {no_new_comments_count} 次沒有新評論，確認到底部，停止滾動")
                        break
                    else:
                        no_new_comments_count = max(0, no_new_comments_count - 2)  # 減少計數，繼續滾動
                # 如果已經到底部但頁面高度還在增長，重置計數器（可能還有內容在載入）
                elif is_at_bottom and height_growing:
                    no_new_comments_count = max(0, no_new_comments_count - 1)  # 減少計數，給更多機會
            else:
                no_new_comments_count = 0
                # 每 50 次滾動輸出一次進度（更頻繁的進度更新）
                if scroll_attempts % 50 == 0:
                    elapsed_time = time.time() - scroll_start_time
                    logger.info(f"📊 滾動進度：{scroll_attempts} 次，已載入 {current_comment_count} 個評論，耗時 {elapsed_time:.1f} 秒（{elapsed_time/60:.1f} 分鐘）")
                # 每 500 次滾動輸出更詳細的進度
                if scroll_attempts % 500 == 0:
                    elapsed_time = time.time() - scroll_start_time
                    avg_time_per_comment = elapsed_time / current_comment_count if current_comment_count > 0 else 0
                    scroll_speed = scroll_attempts / elapsed_time if elapsed_time > 0 else 0
                    logger.info(f"📈 詳細進度：已滾動 {scroll_attempts} 次，載入 {current_comment_count} 個評論，"
                              f"平均 {avg_time_per_comment:.3f} 秒/評論，滾動速度 {scroll_speed:.1f} 次/秒")
                
            last_comment_count = current_comment_count
            last_height = new_height
                
        except Exception as e:
                # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                try:
                    error_msg = str(e)
                    # 如果是 timeout 錯誤，不中斷，而是等待後繼續
                    if "timeout" in error_msg.lower() or "timed out" in error_msg.lower():
                        logger.warning(f"⚠️ 滾動過程中發生 timeout，等待 3 秒後繼續...")
                        time.sleep(3)
                        # 嘗試重新獲取 driver 狀態
                        try:
                            driver.execute_script("return document.readyState;")
                        except:
                            logger.error(f"❌ Driver 已失效，停止滾動")
                            break
                        continue  # 繼續滾動，不中斷
                    else:
                        logger.error(f"❌ 滾動過程中出錯: {e}")
                        # 非 timeout 錯誤，等待後繼續嘗試
                        time.sleep(2)
                        continue
                except (ValueError, OSError):
                    pass  # 忽略 I/O 錯誤
                # 不 break，繼續嘗試
    
    # 最後強制滾動到最底部，確保所有內容都載入
    try:
        logger.info("🔽 進行最後的強制滾動到底部確認...")
        for final_attempt in range(10):  # 強制滾動10次
            try:
                driver.execute_script("window.scrollTo(0, document.documentElement.scrollHeight);")
                time.sleep(1)  # 每次等待1秒
                
                # 檢查是否真的到底部
                final_scroll = driver.execute_script("return window.pageYOffset || document.documentElement.scrollTop;")
                final_height = driver.execute_script("return document.documentElement.scrollHeight;")
                final_window_height = driver.execute_script("return window.innerHeight;")
                
                if final_scroll + final_window_height >= final_height - 50:
                    # 已經到底部，再等待2秒確保內容載入
                    time.sleep(2)
                    break
            except:
                time.sleep(1)
                continue
    except Exception as e:
        try:
            logger.warning(f"⚠️ 強制滾動到底部時出錯: {e}")
        except:
            pass
    
    # 獲取最終評論數量
    try:
        final_comments = driver.find_elements(By.XPATH, '//*[@id="contents"]/ytd-comment-thread-renderer')
        elapsed_time = time.time() - scroll_start_time
        logger.info(f"✅ 滾動完成！共載入 {len(final_comments)} 個評論，耗時 {elapsed_time:.1f} 秒（{elapsed_time/60:.1f} 分鐘）")
    except Exception as e:
        try:
            logger.warning(f"⚠️ 無法獲取最終評論數量: {e}")
        except:
            pass
    
    all_buttons, button_info = collect_reply_buttons_only(driver)
    
    try:
        logger.info(f"📋 收集到 {len(all_buttons)} 個回覆按鈕")
    except:
        pass

    return all_buttons

def collect_reply_buttons_only(driver):
    """🔥 簡化版：只收集回覆按鈕（增加 timeout 處理）"""
    reply_buttons = []
    
    # 直接找所有回覆按鈕（增加重試機制）
    max_retries = 3
    for retry in range(max_retries):
        try:
            buttons = driver.find_elements(By.CSS_SELECTOR, 'button[aria-label*=" 則回覆"]')
            for button in buttons:
                try:
                    if button.is_displayed() and button.is_enabled():
                        reply_buttons.append(button)
                except:
                    # 如果按鈕狀態檢查失敗，跳過這個按鈕
                    continue
            break  # 成功則跳出重試循環
        except Exception as e:
            error_msg = str(e)
            # 如果是 timeout 錯誤，重試
            if "timeout" in error_msg.lower() or "timed out" in error_msg.lower():
                if retry < max_retries - 1:
                    logger.warning(f"⚠️ 收集回覆按鈕時發生 timeout，等待 2 秒後重試 ({retry + 1}/{max_retries})...")
                    time.sleep(2)
                    continue
                else:
                    logger.warning(f"⚠️ 收集回覆按鈕時出錯（已重試 {max_retries} 次）: {e}")
            else:
                # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                try:
                    logger.warning(f"⚠️ 收集回覆按鈕時出錯: {e}")
                except (ValueError, OSError):
                    pass  # 忽略 I/O 錯誤
                break
    
    return reply_buttons, []  # 返回空的 button_info

def click_reply_buttons(driver, all_buttons):
    """🔥 第二步：點擊所有回覆按鈕（優化：減少等待時間）"""
    
    clicked_count = 0
    
    for i, button in enumerate(all_buttons):
        try:
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", button)
            time.sleep(0.1)  # 減少等待時間：0.2 -> 0.1
            driver.execute_script("arguments[0].click();", button)
            clicked_count += 1
            time.sleep(0.2)  # 減少等待時間：0.5 -> 0.2
        except:
            continue
    
    return clicked_count

def collect_all_comments_data(driver, button_info=None):
    """🔥 第三步：使用 innerText 解析整個頁面"""
    
    # print("📊 第三步：開始使用 innerText 解析整個頁面...")
    
    # 滾動到頂部
    driver.execute_script("window.scrollTo(0, 0);")
    time.sleep(2)
    
    # 找到所有評論線程
    comment_threads = driver.find_elements(By.CSS_SELECTOR, 'ytd-comment-thread-renderer')
    
    all_comments = []
    
    # 🔥 使用 innerText 批量處理每個 thread
    # print("⚡ 使用 innerText 批量處理...")
    
    for i, thread in enumerate(comment_threads):
        try:
            # 直接使用 innerText 解析，不需要複雜的參數
            comment_data = extract_comment_data(thread, driver)
            if comment_data:
                all_comments.append(comment_data)
                
            # 每10個評論輸出一次進度
            if (i + 1) % 10 == 0 or i == len(comment_threads) - 1:
                # print(f"✅ 已處理 {i+1}/{len(comment_threads)} 個評論")
                pass
                
        except Exception as e:
            # print(f"❌ 處理評論 {i+1} 失敗: {e}")
                                continue
                    
    return all_comments


def extract_comment_data(thread, driver):
    """🔥 完全使用 innerText 提取評論資料（主留言 + 回覆）"""
    try:
        # 🔥 使用 innerText 一次性抓取整個 thread 的文字
        thread_text = thread.get_attribute('innerText') or ''
        
        if not thread_text.strip():
            return None
        
        # 解析 thread 文字
        lines = [line.strip() for line in thread_text.split('\n') if line.strip()]
        
        if len(lines) < 3:
            return None
        
        # 主留言解析
        main_comment = parse_main_comment(lines)
        
        # 回覆解析
        replies = parse_replies(lines)
        
        return {
            '主留言': main_comment,
            '回覆': replies
        }
        
    except Exception as e:
        # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
        try:
            logger.warning(f"⚠️ 提取評論資料失敗: {e}")
        except (ValueError, OSError):
            pass  # 忽略 I/O 錯誤
        return None

def parse_main_comment(lines):
    """解析主留言 - 完全參考 test_fast_extraction.py"""
    try:
        # 第一行通常是用戶名
        username = lines[0] if lines else "未知用戶"
        
        # 尋找時間（通常包含"天前"、"小時前"等）
        time_line = ""
        content_start = 1
        
        for i, line in enumerate(lines[1:], 1):
            if any(keyword in line for keyword in ["天前", "小時前", "分鐘前", "週前", "月前", "年前", "ago"]):
                time_line = line
                content_start = i + 1
                break
        
        # 內容從時間後開始，到回覆前結束
        content_lines = []
        reply_start = len(lines)
        
        # 尋找回覆開始的位置（通常有"回覆"按鈕或回覆用戶名）
        for i, line in enumerate(lines[content_start:], content_start):
            if "回覆" in line or (i > content_start and "@" in line):
                reply_start = i
                break
            content_lines.append(line)
        
        content = " ".join(content_lines) if content_lines else "未知內容"
        
        # 尋找按讚數（通常在內容後）
        likes = "0"
        for line in content_lines:
            if line.isdigit():
                likes = line
                break
        
        return {
            '用戶名': username,
            '留言時間': time_line or "未知時間",
            '留言內容': content,
            '按讚數': likes
        }

    except Exception as e:
        logger.warning(f"⚠️ 解析主留言失敗: {e}")
        return {
            '用戶名': "未知用戶",
            '留言時間': "未知時間", 
            '留言內容': "未知內容",
            '按讚數': "0"
        }

def parse_replies(lines):
    """解析回覆 - 完全參考 test_fast_extraction.py"""
    replies = []
    
    try:
        # 尋找回覆開始位置
        reply_start = -1
        for i, line in enumerate(lines):
            if "回覆" in line and ("按鈕" in line or line.strip() == "回覆"):
                reply_start = i
                break
        
        if reply_start == -1:
            return replies
        
        # 從回覆開始位置解析
        i = reply_start + 1  # 跳過"回覆"按鈕行
        
        while i < len(lines):
            current_line = lines[i].strip()
            
            # 跳過翻譯按鈕等不需要的文字
            if is_unwanted_text(current_line):
                i += 1
                continue
            
            # 尋找回覆用戶名（以@開頭且不是特殊字符）
            if current_line.startswith("@") and len(current_line) > 1:
                reply_data = {}
                reply_data['回覆留言用戶'] = current_line
                
                # 下一行可能是時間
                if i + 1 < len(lines):
                    next_line = lines[i + 1].strip()
                    if any(keyword in next_line for keyword in ["天前", "小時前", "分鐘前", "週前", "月前", "年前"]):
                        reply_data['回覆留言時間'] = next_line
                        i += 2
                    else:
                        reply_data['回覆留言時間'] = "未知時間"
                        i += 1
                else:
                    reply_data['回覆留言時間'] = "未知時間"
                    i += 1
                
                # 收集內容直到遇到下一個回覆用戶名或數字按讚數
                content_lines = []
                while i < len(lines):
                    current_line = lines[i].strip()
                    
                    # 跳過不需要的文字
                    if is_unwanted_text(current_line):
                        i += 1
                        continue
        
                    # 如果遇到下一個@用戶名（且不是內容中的@標記），停止收集內容
                    if current_line.startswith("@") and len(current_line) > 1:
                        # 檢查是否為新的回覆用戶名（通常後面跟著時間）
                        is_new_reply = False
                        if i + 1 < len(lines):
                            next_line = lines[i + 1].strip()
                            if any(keyword in next_line for keyword in ["天前", "小時前", "分鐘前", "週前", "月前", "年前"]):
                                is_new_reply = True
                        
                        if is_new_reply:
                            break
                    else:
                        # 這是內容中的@標記，繼續收集
                        content_lines.append(current_line)
                        i += 1
                        continue
                    
                    # 如果是純數字，可能是按讚數
                    if current_line.isdigit():
                        reply_data['回覆留言按讚數'] = current_line
                        i += 1
                        break
                    
                    # 收集內容
                    if current_line:  # 跳過空行
                        content_lines.append(current_line)
                        i += 1
                
                reply_data['回覆留言內容'] = " ".join(content_lines) if content_lines else "未知內容"
                reply_data['回覆留言按讚數'] = reply_data.get('回覆留言按讚數', '0')
                
                replies.append(reply_data)
            else:
                i += 1
        
        return replies
        
    except Exception as e:
        logger.warning(f"⚠️ 解析回覆失敗: {e}")
        return []

def parse_reply_text(reply_text):
    """解析單個回覆的文字內容 - 修正版本，處理翻譯按鈕和@標記問題"""
    try:
        lines = [line.strip() for line in reply_text.split('\n') if line.strip()]
        
        if len(lines) < 2:
            return None
        
        # 過濾掉不需要的文字
        filtered_lines = []
        for line in lines:
            if not is_unwanted_text(line):
                filtered_lines.append(line)
        
        if len(filtered_lines) < 2:
            return None
        
        # 第一行通常是用戶名
        username = filtered_lines[0] if filtered_lines else "未知用戶"
        
        # 尋找時間（通常包含"天前"、"小時前"等）
        time_line = ""
        content_start = 1
        
        for i, line in enumerate(filtered_lines[1:], 1):
            if any(keyword in line for keyword in ["天前", "小時前", "分鐘前", "週前", "月前", "年前", "ago"]):
                time_line = line
                content_start = i + 1
                break
        
        # 內容從時間後開始
        content_lines = []
        for i in range(content_start, len(filtered_lines)):
            line = filtered_lines[i]
            
            # 如果是純數字，可能是按讚數
            if line.isdigit():
                break
            
            # 收集內容
            content_lines.append(line)
        
        content = " ".join(content_lines) if content_lines else "未知內容"
        
        # 尋找按讚數（通常在內容後）
        likes = "0"
        for line in filtered_lines[content_start:]:
            if line.isdigit():
                likes = line
                break
        
        return {
            '用戶名': username,
            '留言時間': time_line or "未知時間",
            '留言內容': content,
            '按讚數': likes
        }
                    
    except Exception as e:
        logger.warning(f"⚠️ 解析回覆文字失敗: {e}")
        return None

def is_unwanted_text(text):
    """檢查是否為不需要的文字"""
    unwanted_keywords = [
        "翻譯成中文（台灣）",
        "翻譯成中文",
        "Translate to Chinese",
        "翻譯",
        "Translate",
        "回覆",
        "Reply",
        "喜歡",
        "不喜歡",
        "Like",
        "Dislike",
        "分享",
        "Share",
        "更多",
        "More",
        "動作選單",
        "Action menu",
        "按鈕",
        "button",
        "按讚",
        "讚",
        "不讚"
    ]
    
    return any(keyword in text for keyword in unwanted_keywords)


def convert_relative_time_to_datetime(relative_time):
    """將相對時間轉換為datetime物件"""
    if not relative_time or relative_time == "未知時間":
        return datetime.now()
    
    now = datetime.now()
    
    # 清理字符串，移除前綴如「直播時間：」、「首播：」等
    cleaned_time = relative_time.strip()
    if '：' in cleaned_time:
        cleaned_time = cleaned_time.split('：')[-1].strip()
    if ':' in cleaned_time:
        cleaned_time = cleaned_time.split(':')[-1].strip()
    
    try:
        # 處理各種時間格式，支援有空格和沒空格的版本
        # 分鐘前/分鐘
        if "分鐘前" in cleaned_time or "分鐘" in cleaned_time or " 分鐘前" in cleaned_time or " 分鐘" in cleaned_time:
            match = re.search(r'(\d+)\s*分鐘', cleaned_time)
            if match:
                minutes = int(match.group(1))
                return now - timedelta(minutes=minutes)
        
        # 小時前/小時
        elif "小時前" in cleaned_time or "小時" in cleaned_time or " 小時前" in cleaned_time or " 小時" in cleaned_time:
            match = re.search(r'(\d+)\s*小時', cleaned_time)
            if match:
                hours = int(match.group(1))
                return now - timedelta(hours=hours)
        
        # 天前/天
        elif "天前" in cleaned_time or "天" in cleaned_time or " 天前" in cleaned_time or " 天" in cleaned_time:
            match = re.search(r'(\d+)\s*天', cleaned_time)
            if match:
                days = int(match.group(1))
                return now - timedelta(days=days)
        
        # 週前/週
        elif "週前" in cleaned_time or "週" in cleaned_time or " 週前" in cleaned_time or " 週" in cleaned_time:
            match = re.search(r'(\d+)\s*週', cleaned_time)
            if match:
                weeks = int(match.group(1))
                return now - timedelta(weeks=weeks)
        
        # 個月前/月
        elif "個月前" in cleaned_time or "月" in cleaned_time or " 個月前" in cleaned_time or " 月" in cleaned_time:
            match = re.search(r'(\d+)\s*個月?', cleaned_time)
            if match:
                months = int(match.group(1))
                return now - timedelta(days=months * 30)
        
        # 年前/年
        elif "年前" in cleaned_time or "年" in cleaned_time or " 年前" in cleaned_time or " 年" in cleaned_time:
            match = re.search(r'(\d+)\s*年', cleaned_time)
            if match:
                years = int(match.group(1))
                return now - timedelta(days=years * 365)
        
    except Exception as e:
        logger.warning(f"⚠️ 時間解析失敗: {relative_time} -> {e}")
    
    # 如果無法解析，返回當前時間
    return now


def crawl_youtube_comments(name, headless=True, num_threads=5, last_crawled_time=None, target_type="legislator", urls=None):
    """
    爬取YouTube評論
    
    Args:
        name: 目標名稱（用於檔案命名）
        headless: 是否使用 headless 模式
        num_threads: 執行緒數（此函數使用單執行緒，此參數保留兼容性）
        last_crawled_time: 最後爬取時間（保留兼容性）
        target_type: 目標類型（legislator, politician, event）
        urls: 直接提供的 URL 列表（如果提供則跳過檔案讀取）
    """
    current_dir = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.join(current_dir, "data", "youtube", target_type)
    os.makedirs(output_dir, exist_ok=True)
    
    # 讀取URLs
    if urls is None:
        # 從檔案讀取 URLs
        href_dir = os.path.join(current_dir, "href", "youtube", target_type)
        urls_file = os.path.join(href_dir, f"{name}.json")
        if not os.path.exists(urls_file):
            logger.error(f"❌ 找不到URLs檔案: {urls_file}")
            return []
        
        with open(urls_file, 'r', encoding='utf-8') as f:
            urls_data = json.load(f)
        
        # 處理新舊URL格式
        if urls_data and isinstance(urls_data[0], dict):
            # 新格式：包含時間信息的字典陣列
            urls = [item["url"] for item in urls_data]
        else:
            # 舊格式：簡單的URL字串陣列
            urls = urls_data
    else:
        # 使用直接提供的 URLs
        logger.info(f"📋 使用直接提供的 URL 列表（{len(urls)} 個）")
    
    logger.info(f"📺 開始爬取 {name} 的 {len(urls)} 個YouTube影片評論")
    
    all_comments = []
    output_file = os.path.join(output_dir, f"{name}.json")
    
    # 如果只有一個 URL，使用單執行緒；多個 URL 使用多執行緒
    if len(urls) > 1:
        # 多執行緒模式（使用瀏覽器池）
        logger.info(f"🚀 使用多執行緒模式處理 {len(urls)} 個影片（建議執行緒數：{min(len(urls), 3)}）")
        return crawl_youtube_comments_with_pool(
            name=name,
            webdriver_pool=None,
            last_crawled_time=last_crawled_time,
            max_threads=min(len(urls), 3),  # 最多3個執行緒同時處理
            target_type=target_type,
            urls=urls
        )
    
    # 單執行緒模式（重用瀏覽器）
    driver = None
    try:
        driver = initialize_driver(headless=headless)
        logger.info(f"✅ 瀏覽器驅動建立成功，將重用此實例處理 {len(urls)} 個影片")
        
        for i, url in enumerate(urls):
            try:
                logger.info(f"🔄 處理影片 {i+1}/{len(urls)}: {url[:60]}...")
                driver.get(url)
                time.sleep(5)  # 增加等待時間，確保頁面載入
                
                # 暫停影片播放
                try:
                    video_element = driver.find_element(By.CSS_SELECTOR, 'video')
                    driver.execute_script("arguments[0].pause();", video_element)
                except:
                    pass
                
                # 第一步：滾動到底部並蒐集按鈕
                all_buttons = scroll_to_bottom_and_collect_buttons(driver)
                
                # 第二步：點擊所有按鈕
                clicked_count = click_reply_buttons(driver, all_buttons)
                
                # 第三步：蒐集所有資料
                comments = collect_all_comments_data(driver)
                
                # 獲取影片資訊 - 使用多個備用選擇器
                video_title = "未知標題"
                try:
                    title_selectors = [
                        'h1.ytd-video-primary-info-renderer',
                        '#title.style-scope.ytd-watch-metadata',
                        'h1.ytd-video-primary-info-renderer-title',
                        'h1.ytd-video-primary-info-renderer h1',
                        'h1[class*="title"]',
                        'h1.ytd-video-primary-info-renderer yt-formatted-string',
                        '#title yt-formatted-string',
                        'h1.ytd-video-primary-info-renderer span'
                    ]
                    
                    for selector in title_selectors:
                        try:
                            title_element = driver.find_element(By.CSS_SELECTOR, selector)
                            video_title = title_element.text.strip()
                            if video_title and video_title != "":
                                break
                        except:
                            continue
                            
                    # 如果所有選擇器都失敗，嘗試使用JavaScript
                    if video_title == "未知標題" or video_title == "":
                        try:
                            video_title = driver.execute_script("""
                                var titleElements = document.querySelectorAll('h1.ytd-video-primary-info-renderer, #title, h1[class*="title"]');
                                for (var i = 0; i < titleElements.length; i++) {
                                    var text = titleElements[i].textContent || titleElements[i].innerText;
                                    if (text && text.trim() !== '') {
                                        return text.trim();
                                    }
                                }
                                return '未知標題';
                            """)
                        except:
                            video_title = "未知標題"
                            
                except Exception as e:
                    video_title = "未知標題"
                
                try:
                    channel_name = driver.find_element(By.CSS_SELECTOR, '#channel-name a').text.strip()
                except:
                    channel_name = "未知頻道"
                
                # 建立資料結構
                video_data = {
                    "影片網址": url,
                    "影片標題": video_title,
                    "頻道名稱": channel_name,
                    "留言資料": comments,
                    "爬取時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "評論總數": len(comments),
                    "回覆總數": sum(len(comment.get('回覆', [])) for comment in comments)
                }
                
                all_comments.append(video_data)
                
                # 使用 json_utils 的 append_json_data 函數，更安全
                try:
                    from json_utils import append_json_data
                    append_json_data(output_file, [video_data], unique_key='影片網址')
                except Exception as e:
                    logger.warning(f"⚠️ 保存數據失敗: {e}")
                    # 如果失敗，回退到原來的 safe_save_json
                    safe_save_json(all_comments, output_file)
                
                logger.info(f"✅ 完成處理影片 {i+1}/{len(urls)}: {video_title[:50]}...")
           
            except Exception as e:
                # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
                try:
                    logger.error(f"❌ 處理影片 {i+1}/{len(urls)} 失敗: {e}")
                except (ValueError, OSError):
                    pass  # 忽略 I/O 錯誤
                continue  # 繼續處理下一個影片
                
    finally:
        # 在所有影片處理完成後才關閉瀏覽器
        if driver:
            try:
                driver.quit()
                logger.info(f"✅ 瀏覽器驅動已關閉（已處理 {len(urls)} 個影片）")
            except Exception as e:
                logger.warning(f"⚠️ 關閉瀏覽器時發生錯誤: {e}")
    
    return all_comments

class SimpleWebDriverPool:
    """簡單的瀏覽器池，重用瀏覽器實例"""
    def __init__(self, pool_size=3, headless=True):
        self.pool_size = pool_size
        self.headless = headless
        self.drivers = []
        self.lock = threading.Lock()
        self._initialize_pool()
    
    def _initialize_pool(self):
        """初始化瀏覽器池"""
        logger.info(f"🔧 初始化瀏覽器池，大小: {self.pool_size}")
        for i in range(self.pool_size):
            try:
                driver = initialize_driver(headless=self.headless)
                self.drivers.append(driver)
                logger.info(f"✅ 瀏覽器池 [{i+1}/{self.pool_size}] 建立成功")
            except Exception as e:
                logger.error(f"❌ 瀏覽器池 [{i+1}/{self.pool_size}] 建立失敗: {e}")
    
    def get_driver(self):
        """獲取一個可用的瀏覽器實例（上下文管理器）"""
        return WebDriverContext(self)
    
    def acquire_driver(self):
        """獲取一個可用的瀏覽器實例"""
        with self.lock:
            if self.drivers:
                return self.drivers.pop()
            # 如果池中沒有可用瀏覽器，創建一個新的
            logger.warning("⚠️ 瀏覽器池已用盡，創建臨時瀏覽器")
            return initialize_driver(headless=self.headless)
    
    def release_driver(self, driver):
        """釋放瀏覽器實例回池中"""
        with self.lock:
            if len(self.drivers) < self.pool_size:
                self.drivers.append(driver)
            else:
                # 如果池已滿，關閉多餘的瀏覽器
                try:
                    driver.quit()
                except:
                    pass
    
    def cleanup(self):
        """清理所有瀏覽器實例"""
        with self.lock:
            for driver in self.drivers:
                try:
                    driver.quit()
                except:
                    pass
            self.drivers.clear()
            logger.info("✅ 瀏覽器池已清理")

class WebDriverContext:
    """瀏覽器上下文管理器，自動獲取和釋放"""
    def __init__(self, pool):
        self.pool = pool
        self.driver = None
    
    def __enter__(self):
        self.driver = self.pool.acquire_driver()
        return self.driver
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.driver:
            self.pool.release_driver(self.driver)

def crawl_youtube_comments_with_pool(name, webdriver_pool=None, last_crawled_time=None, max_threads=3, target_type="legislator", urls=None):
    """
    使用瀏覽器池爬取YouTube評論 - 優化版本（重用瀏覽器）
    
    Args:
        name: 目標名稱（用於檔案命名）
        webdriver_pool: 瀏覽器池（如果提供則使用，否則創建新的）
        last_crawled_time: 最後爬取時間（保留兼容性）
        max_threads: 最大執行緒數
        target_type: 目標類型（legislator, politician, event）
        urls: 直接提供的 URL 列表（如果提供則跳過檔案讀取）
    """
    current_dir = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.join(current_dir, "data", "youtube", target_type)
    os.makedirs(output_dir, exist_ok=True)
    
    # 讀取URLs
    if urls is None:
        # 從檔案讀取 URLs
        href_dir = os.path.join(current_dir, "href", "youtube", target_type)
        urls_file = os.path.join(href_dir, f"{name}.json")
        if not os.path.exists(urls_file):
            logger.error(f"❌ 找不到URLs檔案: {urls_file}")
            return []

        with open(urls_file, 'r', encoding='utf-8') as f:
            urls_data = json.load(f)
        
        # 處理新舊URL格式
        if urls_data and isinstance(urls_data[0], dict):
            # 新格式：包含時間信息的字典陣列
            urls = [item["url"] for item in urls_data]
        else:
            # 舊格式：簡單的URL字串陣列
            urls = urls_data
    else:
        # 使用直接提供的 URLs
        logger.info(f"📋 使用直接提供的 URL 列表（{len(urls)} 個）")
    
    logger.info(f"📺 開始爬取 {name} 的 {len(urls)} 個YouTube影片評論（使用瀏覽器池，{max_threads} 個執行緒）")
    
    # 🔒 線程安全的資料收集和即時保存
    all_comments = []
    comments_lock = threading.Lock()
    output_file = os.path.join(output_dir, f"{name}.json")
    
    def safe_append_and_save(video_data):
        """線程安全地添加評論資料並即時保存"""
        with comments_lock:
            all_comments.append(video_data)
            # 只保存新增的數據，避免重複讀取和合併
            try:
                # 使用 json_utils 的 append_json_data 函數，更安全
                from json_utils import append_json_data
                append_json_data(output_file, [video_data], unique_key='影片網址')
            except Exception as e:
                logger.warning(f"⚠️ 保存數據失敗: {e}")
                # 如果失敗，回退到原來的 safe_save_json
                safe_save_json(all_comments, output_file)
    
    # 創建瀏覽器池（如果沒有提供）
    pool = webdriver_pool
    if pool is None:
        pool = SimpleWebDriverPool(pool_size=max_threads, headless=True)
        use_internal_pool = True
    else:
        use_internal_pool = False
    
    try:
        with ThreadPoolExecutor(max_workers=max_threads) as executor:
            future_to_url = {}
        
            for i, url in enumerate(urls):
                future = executor.submit(process_single_video, url, i+1, len(urls), pool, target_type)
                future_to_url[future] = url
            
            for future in as_completed(future_to_url):
                url = future_to_url[future]
                try:
                    video_data = future.result()
                    if video_data:
                        safe_append_and_save(video_data)
                except Exception as e:
                    logger.error(f"❌ 處理影片失敗: {e}")
    finally:
        # 清理內部創建的瀏覽器池
        if use_internal_pool:
            pool.cleanup()
    
    # 爬蟲完成後清理 Chrome 緩存
    cleanup_chrome_cache()
    
    return all_comments

def process_single_video(url, index, total, webdriver_pool=None, target_type="legislator"):
    """處理單個影片"""
    try:
        # 使用傳入的 webdriver_pool 或創建新的 driver
        if webdriver_pool:
            with webdriver_pool.get_driver() as driver:
                driver.get(url)
                time.sleep(5)
                
                # 暫停影片播放
                try:
                    video_element = driver.find_element(By.CSS_SELECTOR, 'video')
                    driver.execute_script("arguments[0].pause();", video_element)
                except:
                    pass
                
                # 第一步：滾動到底部並蒐集按鈕
                all_buttons = scroll_to_bottom_and_collect_buttons(driver)
                
                # 第二步：點擊所有按鈕
                clicked_count = click_reply_buttons(driver, all_buttons)
                
                # 第三步：蒐集所有資料
                comments = collect_all_comments_data(driver)
                
                # 獲取影片資訊 - 使用多個備用選擇器
                video_title = "未知標題"
                try:
                    title_selectors = [
                        '#title.style-scope.ytd-watch-metadata'
                    ]
                    
                    for selector in title_selectors:
                        try:
                            title_element = driver.find_element(By.CSS_SELECTOR, selector)
                            video_title = title_element.text.strip()
                            if video_title and video_title != "":
                                break
                        except:
                            continue
                            
                    # 如果所有選擇器都失敗，嘗試使用JavaScript
                    if video_title == "未知標題" or video_title == "":
                        try:
                            video_title = driver.execute_script("""
                                var titleElements = document.querySelectorAll('h1.ytd-video-primary-info-renderer, #title, h1[class*="title"]');
                                for (var i = 0; i < titleElements.length; i++) {
                                    var text = titleElements[i].textContent || titleElements[i].innerText;
                                    if (text && text.trim() !== '') {
                                        return text.trim();
                                    }
                                }
                                return '未知標題';
                            """)
                        except:
                            video_title = "未知標題"
                            
                except Exception as e:
                    video_title = "未知標題"
                
                try:
                    channel_name = driver.find_element(By.CSS_SELECTOR, '#channel-name a').text.strip()
                except:
                    channel_name = "未知頻道"
                
                # 建立資料結構
                video_data = {
                    "影片網址": url,
                    "影片標題": video_title,
                    "頻道名稱": channel_name,
                    "留言資料": comments,
                    "爬取時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "評論總數": len(comments),
                    "回覆總數": sum(len(comment.get('回覆', [])) for comment in comments)
                }
                
                return video_data
        else:
            # 如果沒有 webdriver_pool，這不應該發生（crawl_youtube_comments_with_pool 會創建池）
            # 但為了安全，仍然創建單獨的 driver（不建議使用此路徑）
            logger.warning(f"⚠️ process_single_video: 沒有提供 webdriver_pool，創建臨時 driver（不建議）")
            driver = initialize_driver(headless=True)
            try:
                driver.get(url)
                time.sleep(5)
                
                # 暫停影片播放
                try:
                    video_element = driver.find_element(By.CSS_SELECTOR, 'video')
                    driver.execute_script("arguments[0].pause();", video_element)
                except:
                    pass
                
                # 第一步：滾動到底部並蒐集按鈕
                all_buttons = scroll_to_bottom_and_collect_buttons(driver)
                
                # 第二步：點擊所有按鈕
                clicked_count = click_reply_buttons(driver, all_buttons)
                
                # 第三步：蒐集所有資料
                comments = collect_all_comments_data(driver)
                
                # 獲取影片資訊 - 使用多個備用選擇器
                video_title = "未知標題"
                try:
                    title_selectors = [
                        'h1.ytd-video-primary-info-renderer',
                        '#title.style-scope.ytd-watch-metadata',
                        'h1.ytd-video-primary-info-renderer-title',
                        'h1.ytd-video-primary-info-renderer h1',
                        'h1[class*="title"]',
                        'h1.ytd-video-primary-info-renderer yt-formatted-string',
                        '#title yt-formatted-string',
                        'h1.ytd-video-primary-info-renderer span'
                    ]
                    
                    for selector in title_selectors:
                        try:
                            title_element = driver.find_element(By.CSS_SELECTOR, selector)
                            video_title = title_element.text.strip()
                            if video_title and video_title != "":
                                break
                        except:
                            continue
                            
                    # 如果所有選擇器都失敗，嘗試使用JavaScript
                    if video_title == "未知標題" or video_title == "":
                        try:
                            video_title = driver.execute_script("""
                                var titleElements = document.querySelectorAll('h1.ytd-video-primary-info-renderer, #title, h1[class*="title"]');
                                for (var i = 0; i < titleElements.length; i++) {
                                    var text = titleElements[i].textContent || titleElements[i].innerText;
                                    if (text && text.trim() !== '') {
                                        return text.trim();
                                    }
                                }
                                return '未知標題';
                            """)
                        except:
                            video_title = "未知標題"
                            
                except Exception as e:
                    video_title = "未知標題"
                
                try:
                    channel_name = driver.find_element(By.CSS_SELECTOR, '#channel-name a').text.strip()
                except:
                    channel_name = "未知頻道"
                
                # 建立資料結構
                video_data = {
                    "影片網址": url,
                    "影片標題": video_title,
                    "頻道名稱": channel_name,
                    "留言資料": comments,
                    "爬取時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "評論總數": len(comments),
                    "回覆總數": sum(len(comment.get('回覆', [])) for comment in comments)
                }
                
                return video_data
            finally:
                driver.quit()
        
    except Exception as e:
        # 使用 try-except 包裝 print 語句，避免 I/O operation on closed file 錯誤
        try:
            logger.error(f"❌ 處理影片 {index}/{total} 失敗: {e}")
        except (ValueError, OSError):
            pass  # 忽略 I/O 錯誤
        return None

if __name__ == '__main__':
    """
    YouTube 爬蟲測試 - 直接爬取指定影片
    測試 URL: https://www.youtube.com/watch?v=lcontBiJk1o&t=3s
    輸出檔案: 測試.json
    """
    print("🚀 開始 YouTube 爬蟲測試...")
    
    # 測試 URL
    test_url = "https://www.youtube.com/watch?v=lcontBiJk1o&t=3s"
    print(f"📺 測試影片: {test_url}")
    
    # 初始化瀏覽器 (非 headless 模式)
    driver = None
    try:
        print("🔧 初始化瀏覽器...")
        driver = initialize_driver(headless=False)
        print("✅ 瀏覽器初始化成功")
        
        # 導航到測試影片
        print("🌐 導航到測試影片...")
        driver.get(test_url)
        time.sleep(5)  # 等待頁面載入
        
        # 暫停影片播放
        try:
            video_element = driver.find_element(By.CSS_SELECTOR, 'video')
            driver.execute_script("arguments[0].pause();", video_element)
            print("⏸️ 影片已暫停")
        except Exception as e:
            print(f"⚠️ 無法暫停影片: {e}")
        
        # 第一步：滾動到底部並蒐集按鈕
        print("📜 第一步：滾動到底部並蒐集按鈕...")
        all_buttons = scroll_to_bottom_and_collect_buttons(driver)
        
        # 第二步：點擊所有按鈕
        print("🖱️ 第二步：點擊所有按鈕...")
        clicked_count = click_reply_buttons(driver, all_buttons)
        
        # 第三步：使用 innerText 解析整個頁面
        print("📊 第三步：使用 innerText 解析整個頁面...")
        all_comments = collect_all_comments_data(driver)
        
        print(f"🔘 點擊了 {clicked_count} 個回覆按鈕")
        print(f"💬 提取到 {len(all_comments)} 個完整評論（包含回覆）")
        
        # 獲取影片資訊
        print("📊 獲取影片資訊...")
        
        # 獲取影片標題 - 使用多個備用選擇器
        try:
            title_selectors = [
                'h1.ytd-video-primary-info-renderer',
                '#title.style-scope.ytd-watch-metadata',
                'h1.ytd-video-primary-info-renderer-title',
                'h1.ytd-video-primary-info-renderer h1'
            ]
            
            video_title = "未知標題"
            for selector in title_selectors:
                try:
                    title_element = driver.find_element(By.CSS_SELECTOR, selector)
                    video_title = title_element.text.strip()
                    if video_title:
                        break
                except:
                    continue
        except:
            video_title = "未知標題"
        # 獲取頻道名稱
        try:
            channel_name = driver.find_element(By.CSS_SELECTOR, '#channel-name a').text.strip()
        except:
            channel_name = "未知頻道"
        
        # 獲取觀看次數
        try:
            parent_element = driver.find_element(By.CSS_SELECTOR, 'div#leading-section')
            child_elements = parent_element.find_elements(By.CSS_SELECTOR, 'span.style-scope.yt-formatted-string')
            view_count = 0
            for span in child_elements:
                text = span.text.strip()
                cleaned_text = text.replace(',', '').strip()
                if cleaned_text.isdigit():
                    view_count = int(cleaned_text)
                    break
        except:
            view_count = 0
        # 獲取發布時間
        try:
            publish_time = driver.find_element(By.CSS_SELECTOR, '#info span').text.strip()
        except:
            publish_time = "未知時間"
        
        # 建立最終資料結構
        final_data = {
            "影片網址": test_url,
            "影片標題": video_title,
            "頻道名稱": channel_name,
            "觀看次數": view_count,
            "發布時間": publish_time,
            "留言資料": all_comments,
        }
        
        print("🎉 測試完成！")
        print(f"📊 統計資料:")
        print(f"   - 影片標題: {final_data['影片標題']}")
        print(f"   - 頻道名稱: {final_data['頻道名稱']}")
        print(f"   - 觀看次數: {final_data['觀看次數']}")
        print(f"   - 發布時間: {final_data['發布時間']}")
                
    except Exception as e:
        print(f"❌ 測試過程中發生錯誤: {e}")
        import traceback
        traceback.print_exc()
    
    finally:
        # 關閉瀏覽器
        if driver:
            try:
                driver.quit()
                print("🔚 瀏覽器已關閉")
            except Exception as e:
                print(f"⚠️ 關閉瀏覽器時發生錯誤: {e}")
    