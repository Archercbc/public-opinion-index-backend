import os
import json
import time
import threading
import re
from datetime import datetime, timedelta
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

def initialize_driver(headless=True):
    options = webdriver.ChromeOptions()
    if headless:
        options.add_argument('--headless')
        options.add_argument('--mute-audio') # 靜音
    options.add_argument('--window-size=1920,1080')
    driver = webdriver.Chrome(options=options)
    driver.maximize_window()
    return driver

def search_youtube_videos(name, output_dir='./href/youtube_urls', headless=True):
    os.makedirs(output_dir, exist_ok=True)
    driver = initialize_driver(headless)
    driver.get("https://www.youtube.com/")
    time.sleep(3)
    search_box = driver.find_element(By.NAME, "search_query")
    search_box.clear()
    search_box.send_keys(name)
    search_box.send_keys(Keys.RETURN)
    time.sleep(3)
    video_data = []
    processed_urls = set()
    last_new_url_time = time.time()
    max_scrolls = 100
    max_wait_time = 10
    counter = 0
    while counter <= max_scrolls:
        try:
            driver.execute_script("window.scrollBy(0, 3000)")
            time.sleep(2)
            video_containers = driver.find_elements(By.CSS_SELECTOR, "ytd-video-renderer")
            new_url_found = False
            for container in video_containers:
                try:
                    thumbnail = container.find_element(By.CSS_SELECTOR, "a#thumbnail")
                    url = thumbnail.get_attribute('href')
                    try:
                        time_element = container.find_element(By.XPATH, ".//span[contains(@class, 'style-scope ytd-video-meta-block')][2]")
                        upload_time = time_element.text
                    except:
                        upload_time = "Unknown"
                    if url and url not in processed_urls:
                        processed_urls.add(url)
                        data_entry = {'url': url, 'time': upload_time}
                        video_data.append(data_entry)
                        new_url_found = True
                        last_new_url_time = time.time()
                except Exception:
                    continue
            if not new_url_found and (time.time() - last_new_url_time) > max_wait_time:
                break
            counter += 1
        except Exception:
            time.sleep(2)
    driver.quit()
    timestamp = datetime.now().strftime("%Y%m%d")
    filename = f"{output_dir}/video_urls_{name}.json"
    with open(filename, 'w', encoding='utf-8') as f:
        json.dump(video_data, f, ensure_ascii=False, indent=4)
    return filename, video_data
def scroll_to_bottom( driver):
        """滾動到底部，直到沒有新留言載入，並記錄最終的頁面高度"""
        last_comment_count = 0
        no_new_comments_count = 0
        max_no_new_comments = 6
        last_height = driver.execute_script("return document.documentElement.scrollHeight")  # 初始頁面高度
        while True:
            driver.execute_script("window.scrollBy(0, 500);")  # 滾動一定距離
            time.sleep(1)
            comments = driver.find_elements(By.XPATH, '//*[@id="contents"]/ytd-comment-thread-renderer')
            current_comment_count = len(comments)
            if current_comment_count == last_comment_count:
                no_new_comments_count += 1
                if no_new_comments_count >= max_no_new_comments:
                    last_height = driver.execute_script("return document.documentElement.scrollHeight")  # 記錄當前頁面高度
                    break
            else:
                no_new_comments_count = 0
            last_comment_count = current_comment_count
        return last_height  # 返回最終頁面高度

def get_buttons( driver):
    """滾動頁面並獲取所有可點擊的按鈕"""
    last_height = scroll_to_bottom(driver)  # 滾動頁面到底部，並獲取最終頁面高度
    reply_buttons = driver.find_elements(By.CSS_SELECTOR, 'button[aria-label*="則回覆"]')
    more_reply_buttons = driver.find_elements(By.CSS_SELECTOR, 'button[aria-label*="顯示更多回覆"]')
    show_more_buttons = driver.find_elements(By.CSS_SELECTOR, 'span[aria-label*="顯示完整內容"]')
    return reply_buttons + more_reply_buttons + show_more_buttons, last_height  # 返回按鈕與最終頁面高度

def click_buttons(driver):
    """按順序逐一點擊按鈕，直到按鈕數量不再變化或已經點擊所有按鈕"""
    wait = WebDriverWait(driver, 8)  
    actions = ActionChains(driver)
    last_height = 0  # 用來儲存上一輪的頁面高度
    initial_buttons, _ = get_buttons(driver)  # 計算最初的按鈕數量
    total_buttons = len(initial_buttons)  # 記錄總共需要點擊的按鈕數量
    clicked_buttons = 0  # 記錄已點擊的按鈕數量
    while True:
        buttons, current_height =get_buttons(driver)  # 獲取所有可點擊的按鈕及當前頁面高度

        if len(buttons) == 0:
            break

        # 判斷是否頁面滾動到底部
        if current_height == last_height:
            break

        # 比較目前按鈕數量與已計算的數量
        if len(buttons) == clicked_buttons:
            break
        # 比較目前按鈕數量與已計算的數量
        if clicked_buttons == total_buttons:
            break
        clicked = False
        for i, button in enumerate(buttons):
            if i % 2 == 0:  
                try:                    
                    actions.move_to_element(button).perform()                                        
                    wait.until(EC.element_to_be_clickable(button))                   
                    button.click()
                    clicked = True
                    clicked_buttons += 1
                    actions.move_to_element(button).perform()
                    wait.until(EC.element_to_be_clickable(button))
                    break  # 點擊一個按鈕後結束當前循環
                except Exception as e:
                    continue

        if not clicked:
            break  # 如果沒有可點擊的按鈕，結束程式

        driver.execute_script("window.scrollBy(0, 300);")  # 向下滾動，便於加載新內容
        time.sleep(2)

        last_height = current_height  # 更新頁面高度

def convert_relative_time(relative_time):
    now = datetime.now()
    if "天前" in relative_time:
        days = int(re.search(r'(\d+) 天前', relative_time).group(1))
        actual_time = now - timedelta(days=days)
    elif "小時前" in relative_time:
        hours = int(re.search(r'(\d+) 小時前', relative_time).group(1))
        actual_time = now - timedelta(hours=hours)
    elif "分鐘前" in relative_time:
        minutes = int(re.search(r'(\d+) 分鐘前', relative_time).group(1))
        actual_time = now - timedelta(minutes=minutes)
    elif "秒前" in relative_time:
        seconds = int(re.search(r'(\d+) 秒前', relative_time).group(1))
        actual_time = now - timedelta(seconds=seconds)
    elif "個月前" in relative_time:
        months = int(re.search(r'(\d+) 個月前', relative_time).group(1))
        actual_time = now - timedelta(days=months*30)  # 粗略估計一個月為30天
    elif "年前" in relative_time:
        years = int(re.search(r'(\d+) 年前', relative_time).group(1))
        actual_time = now - timedelta(days=years*365)  # 粗略估計一年為365天
    elif "週前" in relative_time:
        weeks = int(re.search(r'(\d+) 週前', relative_time).group(1))
        actual_time = now - timedelta(weeks=weeks)
    else:
        actual_time = now  # 如果無法解析，則返回當前時間
    return actual_time.strftime('%Y-%m-%d')

def crawl_youtube_comments(name, headless=True, num_threads=8, last_crawled_time=None):
    """
    爬取 YouTube 留言，支援增量式更新
    
    參數:
        name: 要搜尋的關鍵字
        headless: 是否使用無界面模式
        num_threads: 執行緒數量
        last_crawled_time: 上次爬取的時間點
    """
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
    
    # 獲取已處理過的影片 ID
    processed_video_ids = set()
    output_dir = './youtube_data'
    os.makedirs(output_dir, exist_ok=True)
    output_file = f'{output_dir}/youtube_{name}.json'
    
    if os.path.exists(output_file):
        try:
            with open(output_file, 'r', encoding='utf-8') as f:
                existing_data = json.load(f)
                for item in existing_data:
                    if "video_id" in item:
                        processed_video_ids.add(item["video_id"])
        except Exception as e:
            print(f"讀取已處理的影片 ID 時發生錯誤: {e}")
    
    url_json_file, url_data = search_youtube_videos(name, headless=headless)
    
    # 過濾已處理的影片和短片
    filtered_urls = []
    for item in url_data:
        url = item["url"]
        if "/shorts/" in url:
            continue  # 跳過短片
        
        video_id = None
        if "/watch?v=" in url:
            video_id = url.split("v=")[1].split("&")[0]
            if video_id not in processed_video_ids:
                filtered_urls.append(url)
        else:
            filtered_urls.append(url)  # 無法提取ID的情況下，仍然處理
    
    print(f"找到 {len(url_data)} 個影片，其中 {len(filtered_urls)} 個是新的，需要處理")
    
    all_videos_data = []
    # 如果有現有數據，先讀取
    if os.path.exists(output_file):
        try:
            with open(output_file, 'r', encoding='utf-8') as f:
                all_videos_data = json.load(f)
        except Exception as e:
            print(f"讀取現有數據時發生錯誤: {e}")
    
    if not filtered_urls:
        print("沒有新的影片需要處理")
        return output_file
        
    all_videos_data_lock = threading.Lock()
    def process_video_url(url_list, thread_id):
        driver = initialize_driver(headless)
        try:
            for url in url_list:
                try:
                    # 提取影片 ID
                    video_id = None
                    if "/watch?v=" in url:
                        video_id = url.split("v=")[1].split("&")[0]
                    
                    driver.get(url)
                    time.sleep(15)
                    try:
                        video_element = driver.find_element(By.CSS_SELECTOR, 'video')
                        driver.execute_script("arguments[0].pause();", video_element)
                    except Exception as e:
                        print(f"線程 {thread_id}: 無法暫停影片: {e}")
                    time.sleep(1)
                    driver.execute_script(f"window.scrollBy(0, 450);")
                    time.sleep(2)  # 等待頁面加載
                    try:
                        title_element = driver.find_element(By.CSS_SELECTOR, '#title.style-scope.ytd-watch-metadata')
                        video_title = title_element.text
                    except NoSuchElementException:
                        continue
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
                        return
                    try:
                        comment_order = driver.find_element(By.CSS_SELECTOR, '#label.dropdown-trigger.style-scope.yt-dropdown-menu')
                        comment_order.click()
                        time.sleep(1)
                        comment_order_true = driver.find_element(By.XPATH, '//tp-yt-paper-item[@role="option" and contains(.,"由新到舊")]')
                        comment_order_true.click()
                    except NoSuchElementException:
                        pass
                    time.sleep(2)
                    try:
                        expand_button = driver.find_element(By.XPATH, '//*[@id="expand"]')
                        expand_button.click()
                        time.sleep(2)
                    except NoSuchElementException:
                        pass
                    try:
                        post_time_element = driver.find_element(By.XPATH, '//*[@id="info"]/span[3]')
                        video_publish_time = post_time_element.text
                    except NoSuchElementException:
                        video_publish_time = "未知"
                    try:
                        video_like_element = driver.find_element(By.XPATH, '//*[@id="top-level-buttons-computed"]/segmented-like-dislike-button-view-model/yt-smartimation/div/div/like-button-view-model/toggle-button-view-model/button-view-model/button/div[2]')
                        video_like = video_like_element.text
                    except NoSuchElementException:
                        video_like = "未知"
                    try:
                        view_count_element = driver.find_element(By.XPATH,'//*[@id="info"]/span[1]')
                        view_count = view_count_element.text
                    except NoSuchElementException:
                        view_count = "未知"
                    time.sleep(1)
                    click_buttons(driver)
                
                    driver.execute_script("window.scrollTo(0, 0);")
                    time.sleep(1)

                    scroll_to_bottom(driver)
                    # 初始化儲存留言的結構
                    comments_data = []
                    comment_threads = driver.find_elements(By.XPATH, '//*[@id="contents"]/ytd-comment-thread-renderer')
                    for thread in comment_threads:
                        try:
                            main_user = thread.find_element(By.XPATH, './/*[@id="header-author"]/h3').text.strip()
                            main_time = thread.find_element(By.XPATH, './/*[@id="published-time-text"]').text.strip()
                            main_comment = thread.find_element(By.XPATH, './/*[@id="content-text"]/span').text.strip()
                            main_likes = thread.find_element(By.XPATH, './/*[@id="vote-count-middle"]').text.strip()
                            
                            # 生成留言唯一 ID
                            comment_id = None
                            if video_id:
                                # 使用影片ID、用戶名和時間戳創建留言唯一ID
                                sanitized_user = re.sub(r'[^a-zA-Z0-9]', '', main_user)
                                comment_id = f"{video_id}-{sanitized_user}-{main_time.replace(' ', '-')}"
                            
                            comment_entry = {
                                '主留言': {
                                    '用戶名': main_user,
                                    '留言時間': main_time,
                                    '留言內容': main_comment,
                                    '按讚數': main_likes,
                                    'youtube_comment_id': comment_id
                                },
                                '回覆': []
                            }
                            reply_elements = thread.find_elements(By.CSS_SELECTOR, '#replies .style-scope.ytd-comment-replies-renderer')
                            reply_set = set()
                            for element in reply_elements:
                                reply_user = ""
                                reply_comment = ""
                                reply_time = ""
                                reply_likes = ""
                                try:
                                    reply_user = element.find_element(By.XPATH, './/*[@id="header-author"]/h3').text.strip()
                                except NoSuchElementException:
                                    reply_user = ""
                                try:
                                    reply_comment = element.find_element(By.XPATH, './/*[@id="content-text"]').text.strip()
                                except NoSuchElementException:
                                    reply_comment = ""
                                try:
                                    reply_time = element.find_element(By.XPATH, './/*[@id="published-time-text"]').text.strip()
                                except NoSuchElementException:
                                    reply_time = ""
                                try:
                                    reply_likes = element.find_element(By.XPATH, './/*[@id="vote-count-middle"]').text.strip() or "0"
                                except NoSuchElementException:
                                    reply_likes = "0"
                                reply_entry = (reply_user, reply_time, reply_comment, reply_likes)
                                if reply_entry not in reply_set:
                                    reply_set.add(reply_entry)
                                    comment_entry['回覆'].append({
                                        "回覆留言者": reply_user,
                                        "回覆留言時間": reply_time,
                                        "回覆留言內容": reply_comment,
                                        "回覆留言按讚數": reply_likes
                                    })
                            comments_data.append(comment_entry)
                        except NoSuchElementException:
                            continue                    
                        video_data = {
                            '影片標題': video_title,
                            '影片留言數': span_number,
                            '影片觀看次數': view_count,
                            '影片按讚數': video_like,
                            '影片發布時間': video_publish_time,
                            '留言資料': comments_data,
                            'url': url,
                            'video_id': video_id,
                            'crawl_time': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            'name': name
                    }
                    with all_videos_data_lock:
                        all_videos_data.append(video_data)
                        with open(output_file, 'w', encoding='utf-8') as json_file:
                            json.dump(all_videos_data, json_file, ensure_ascii=False, indent=4)
                except Exception as e:
                    print(f'爬取 {url} 時出錯: {e}')
        finally:
            driver.quit()
    # 多執行緒分配
    num_threads = min(num_threads, len(filtered_urls))
    if num_threads < 1:
        num_threads = 1
    chunk_size = len(filtered_urls) // num_threads
    remainder = len(filtered_urls) % num_threads
    url_chunks = []
    start = 0
    for i in range(num_threads):
        end = start + chunk_size + (1 if i < remainder else 0)
        url_chunks.append(filtered_urls[start:end])
        start = end
    threads = []
    for i in range(num_threads):
        t = threading.Thread(target=process_video_url, args=(url_chunks[i], i+1))
        threads.append(t)
        t.start()
        time.sleep(1.5)
    for t in threads:
        t.join()
    print(f'已儲存 {output_file}')
    return output_file

if __name__ == '__main__':
    crawl_youtube_comments('葉元之') 