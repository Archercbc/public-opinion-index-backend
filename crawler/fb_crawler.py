from dotenv import load_dotenv
load_dotenv()
import os
import re
import json
import time
import random
from datetime import datetime, timedelta
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager

# Facebook 帳號密碼 (建議使用環境變數或設定檔管理)
FB_EMAIL = os.environ.get('FB_EMAIL')
FB_PASSWORD = os.environ.get('FB_PASSWORD')

# -------------------- 基礎操作函數 --------------------

def wait_for_element(driver, by, value, timeout=20):
    """等待元素出現"""
    try:
        return WebDriverWait(driver, timeout).until(
            EC.presence_of_element_located((by, value))
        )
    except TimeoutException:
        print(f"等待元素 {value} 超時")
        return None

def scroll_down(driver, pixels=2000, interval=2):
    """向下滾動指定像素"""
    driver.execute_script(f"window.scrollBy(0, {pixels});")
    time.sleep(interval)

def click_element_by_xpath(driver, xpath):
    """使用 XPath 點擊元素"""
    try:
        element = driver.find_element(By.XPATH, xpath)
        driver.execute_script("arguments[0].click();", element)
        return True
    except NoSuchElementException:
        print(f"找不到 XPath: {xpath} 的元素")
        return False
    except Exception as e:
        print(f"點擊 XPath: {xpath} 的元素失敗: {e}")
        return False

def get_elements_by_xpath(driver, xpath):
    """使用 XPath 獲取多個元素"""
    try:
        return driver.find_elements(By.XPATH, xpath)
    except Exception as e:
        print(f"獲取 XPath: {xpath} 的多個元素失敗: {e}")
        return []

# -------------------- Facebook 特定操作函數 --------------------

def fb_login(driver, email, password):
    """登入 Facebook"""
    driver.get('https://www.facebook.com/?stype=lo&flo=1&deoia=1&jlou=AffOCHL-l0XnC2k68NOvDfMhV_gVYHwCg9E7AhEIZoEJjO5kjS15RlgAT9vEKrUrTkgraIQLBDZanSM1W1KrvXdEIXNKgbybnct2e4NaCMP-gg&smuh=3643&lh=Ac_9HO-wmWZRb1iyP5A')

    email_input = wait_for_element(driver, By.ID, 'email')
    password_input = wait_for_element(driver, By.ID, 'pass')
    if email_input and password_input:
        email_input.send_keys(email)
        password_input.send_keys(password)
        password_input.send_keys(Keys.RETURN)
        time.sleep(65) # 增加等待時間確保登入完成
        print("登入成功或登入過程已開始。")
        # 可以添加登入成功後的驗證
    else:
        print("找不到登入框")

def find_profile_link(driver, name):
    """搜尋人名並取得第一個個人頁面連結"""
    search_url = f'https://www.facebook.com/search/people/?q={name}'
    driver.get(search_url)
    time.sleep(5)
    try:
        profile_link_element = wait_for_element(driver, By.XPATH, "//a[contains(@href, '/profile.php') or contains(@href, '/people/')]")
        if profile_link_element:
            return profile_link_element.get_attribute('href')
    except Exception:
        print(f'找不到 {name} 的 Facebook 個人頁面連結')
    return None

def navigate_to_posts_tab(driver):
    """導航到個人頁面的「貼文」分頁"""
    try:
        posts_tab = wait_for_element(driver, By.XPATH, "//a[contains(@href, '/posts')]")
        if posts_tab:
            posts_tab.click()
            time.sleep(3)
            return True
    except Exception:
        print("找不到或無法點擊「貼文」分頁")
    return False

def click_and_print_tab_elements(driver):
    """模擬 Tab 鍵導航並點擊包含 '則留言' 的元素"""
    try:
        element = wait_for_element(driver, By.CSS_SELECTOR, ".html-div.xdj266r.x11i5rnm.xat24cr.x1mh8g0r.xexx8yu.x4uap5.x18d9i69.xkhd6sd", timeout=10)
        if not element:
            return False

        action = ActionChains(driver)
        action.context_click(element).perform()  # 右鍵點擊
        for _ in range(100):  # 假設最多搜尋 100 次 Tab 鍵
            action.send_keys(Keys.TAB).perform()
            time.sleep(0.1)  # 稍微等待，讓焦點移動完成

            active_element = driver.switch_to.active_element
            if '則留言' in active_element.text:
                try:
                    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", active_element)
                    active_element.click()
                    return True
                except Exception as e:
                    print(f"無法點擊 '則留言' 元素: {e}")
                    continue  # 如果失敗，繼續嘗試導航

        return False

    except Exception as e:
        print(f"click_and_print_tab_elements 發生錯誤: {e}")
        return False

def double_click_on_comment1(driver):
    """點擊 '最相關' 排序"""
    try:
        element = wait_for_element(driver, By.XPATH, "//*[contains(text(), '最相關')]", timeout=10)
        if element:
            ActionChains(driver).click(element).perform()
            return True
    except Exception as e:
        print(f"點擊 '最相關' 元素失敗: {e}")
        return False

def double_click_on_comment2(driver):
    """點擊 '所有留言' 選項"""
    try:
        element = wait_for_element(driver, By.XPATH, "//*[contains(text(), '所有留言')]", timeout=10)
        if element:
            ActionChains(driver).click(element).perform()
            return True
    except Exception as e:
        print(f"點擊 '所有留言' 元素失敗: {e}")
        return False

def process_combined_text(driver):
    """抓取並處理貼文主要內容文本"""
    try:
        elements = driver.find_elements(By.CSS_SELECTOR, '.x193iq5w.xeuugli.x13faqbe.x1vvkbs.x1xmvt09.x1lliihq.x1s928wv.xhkezso.x1gmr53x.x1cpjm7i.x1fgarty.x1943h6x.xudqn12.x3x7a5m.x6prxxf.xvq8zen.xo1l8bm.xzsf02u.x1yc453h')
        all_text_split = []
        for element in elements:
            text = element.text.strip()
            split_text = re.split(r'\n+', text)
            all_text_split.extend(split_text)

        combined_text = ''.join(filter(None, all_text_split)) # 過濾空字串後合併
        combined_text = combined_text.replace('…… 查看更多', '')
        return combined_text
    except Exception as e:
        print(f"處理貼文內容失敗: {e}")
        return ""

def get_last_comment_count(driver):
    """獲取最後一個 '則留言' 元素的數字"""
    try:
        comments_elements = driver.find_elements(By.XPATH, "//*[contains(text(),'則留言')]")
        if comments_elements:
            last_element = comments_elements[-1]
            match = re.search(r'([\d,]+)\s*則留言', last_element.text)
            if match:
                return int(match.group(1).replace(',', ''))
        return None
    except Exception as e:
        print(f"獲取留言數失敗: {e}")
        return None

def scroll_to_bottom_kk(driver, scroll_times=1000, max_no_change_times=5500):
    """模擬按鍵向下滾動"""
    body = driver.find_element(By.TAG_NAME, 'body')
    no_change_count = 0
    previous_height = driver.execute_script("return document.body.scrollHeight")

    for _ in range(scroll_times):
        ActionChains(driver).send_keys(Keys.ARROW_DOWN).perform()
        time.sleep(0.2)
        new_height = driver.execute_script("return document.body.scrollHeight")
        if new_height == previous_height:
            no_change_count += 1
            if no_change_count >= max_no_change_times:
                print("检测到页面底部，停止滚动。")
                break
        else:
            no_change_count = 0
            previous_height = new_height
    print("滚动结束。")

def click_display_block_right_0px_Chang(driver):
    """點擊 '新到舊' 排序"""
    try:
        element = wait_for_element(driver, By.XPATH, "//*[contains(text(), '新到舊')]", timeout=10)
        if element:
            ActionChains(driver).double_click(element).perform()
            print("成功雙擊包含『新到舊』的按鈕。")
            time.sleep(1)
            return True
        return False
    except Exception as e:
        print(f"雙擊『新到舊』按鈕失敗: {e}")
        return False

def click_reply_elements(driver):
    """點擊所有 '則回覆' 按鈕"""
    found_and_clicked = 0
    try:
        container = wait_for_element(driver, By.CSS_SELECTOR, ".html-div.x11i5rnm.xat24cr.x1mh8g0r.xexx8yu.x4uap5.x18d9i69.xkhd6sd.x1gslohp", timeout=10)
        if container:
            elements = driver.execute_script("""
                let container = arguments[0];
                let matches = [];
                container.querySelectorAll('*').forEach(function(el) {
                    if (el.innerText && el.innerText.includes("則回覆")) {
                        matches.push(el);
                    }
                });
                return matches;
            """, container)

            for element in elements:
                try:
                    driver.execute_script("arguments[0].scrollIntoView({ behavior: 'smooth', block: 'center' });", element)
                    time.sleep(0.2)
                    driver.execute_script("arguments[0].click();", element)
                    found_and_clicked += 1
                    time.sleep(0.5)
                except Exception as e:
                    print(f"點擊『則回覆』失敗: {e}")
    except Exception as e:
        print(f"查找或操作『則回覆』元素時發生錯誤: {e}")
    return found_and_clicked

def calculate_date(time_string):
    """根據時間字串計算實際日期"""
    now = datetime.now()
    week_match = re.search(r'(\d+)\s*週', time_string)
    day_match = re.search(r'(\d+)\s*天', time_string)
    hour_match = re.search(r'(\d+)\s*時', time_string)
    minute_match = re.search(r'(\d+)\s*分', time_string)

    calculated_date = now
    if week_match:
        calculated_date = now - timedelta(weeks=int(week_match.group(1)))
    elif day_match:
        calculated_date = now - timedelta(days=int(day_match.group(1)))
    elif hour_match:
        calculated_date = now - timedelta(hours=int(hour_match.group(1)))
    elif minute_match:
        calculated_date = now - timedelta(minutes=int(minute_match.group(1)))

    return calculated_date.strftime('%Y-%m-%d')

def extract_comments(driver, post_info, filename='c-cmtfb-1026-n.json'):
    """提取評論並儲存為 JSON"""
    comments_list = []
    times_list = []
    User_list = []

    try:
        elements = driver.find_elements(By.XPATH, "//*[contains(@class, 'x1r8uery') and contains(@class, 'x1iyjqo2') and contains(@class, 'x6ikm8r') and contains(@class, 'x10wlt62') and contains(@class, 'x1pi30zi')]")

        for element in elements:
            text = element.text
            text = re.sub(r'\s*·\s*', '', text)
            for phrase in ['追蹤', '讚', '回覆', '已編輯', '頭號粉絲', '翻譯年糕']:
                text = text.replace(phrase, '')

            text_lines = [line for line in text.splitlines() if line]
            if len(text_lines) < 2: # 至少需要用戶名和評論
                continue

            user = text_lines[0]
            comment_text = " ".join(text_lines[1:])

            time_match = re.search(r'(\d+\s*[天週分小時])', text)
            comment_time = calculate_date(time_match.group(1)) if time_match else datetime.now().strftime('%Y-%m-%d')

            likes_match = re.search(r'(\d+)\s*個讚', text) # 提取按讚數
            likes = int(likes_match.group(1)) if likes_match else 0

            if comment_text and user:
                comments_list.append(comment_text)
                times_list.append(comment_time)
                User_list.append(user)
                # 注意這裡，likes 也應該被添加到列表中
                # 但目前的程式碼中沒有 likes_list 的定義和使用
                # 如果需要儲存按讚數，您需要創建 likes_list 並在此處添加

        organized_data = organize_comments(comments_list, times_list, [0] * len(comments_list), User_list, post_info, save_to_file=True, filename=filename) # 暫時按讚數都設為0
    except Exception as e:
        print(f"抓取內容失敗: {e}")

def organize_comments(comments_list, times_list, likes_list, User_list, post_info, person_name, save_to_file=False):
    """
    將貼文和留言組織成結構，並根據需要保存為 JSON 文件，
    檔案名包含人名並儲存在 fbdata 資料夾中。
    """
    data_structure = {
        "貼文內容": post_info,
        "留言": []
    }
    for i, comment in enumerate(comments_list):
        data_structure["留言"].append({
            "用戶名": User_list[i],
            "留言時間": times_list[i],
            "留言內容": comment,
            "按讚數": likes_list[i] if i < len(likes_list) else 0
        })

    if save_to_file:
        output_dir = './fbdata'
        filename = f"facebook_{person_name}.json"
        filepath = os.path.join(output_dir, filename)
        os.makedirs(output_dir, exist_ok=True)

        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                try:
                    existing_data = json.load(f)
                except json.JSONDecodeError:
                    existing_data = []
            existing_data.append(data_structure)
        else:
            existing_data = [data_structure]

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(existing_data, f, ensure_ascii=False, indent=4)
        print(f"JSON 文件已更新為 {filepath}")

    return data_structure

def crawl_facebook(name, output_dir='./fbdata', headless=True):
    """主要爬蟲函數"""
    options = webdriver.ChromeOptions()
    if headless:
        #options.add_argument('--headless')
        options.add_argument('--mute-audio')

    options.add_argument('--window-size=1920,1080')
    driver = None
    try:
        driver = webdriver.Chrome(service=webdriver.chrome.service.Service(ChromeDriverManager().install()), options=options)
        fb_login(driver, FB_EMAIL, FB_PASSWORD)
        profile_link = find_profile_link(driver, name)
        if profile_link:
            driver.get(profile_link)
            time.sleep(5)
            navigate_to_posts_tab(driver)

            driver.execute_script("window.scrollBy(0,1500);")

            for _ in range(500): # 減少主滾動次數
                time.sleep(random.uniform(1, 3))
                comment_clicked = click_and_print_tab_elements(driver)
                if comment_clicked:
                    time.sleep(random.uniform(2, 3))
                    double_click_on_comment1(driver)
                    time.sleep(random.uniform(2, 3))
                    double_click_on_comment2(driver)
                    time.sleep(random.uniform(2, 3))
                    post_text = process_combined_text(driver)
                    click_display_block_right_0px_Chang(driver)
                    time.sleep(random.uniform(2, 3))
                    comment_count = get_last_comment_count(driver)
                    if comment_count is not None:
                        scroll_to_bottom_kk(driver, min(comment_count + 500, 2000), 500) # 限制滾動次數
                    else:
                        scroll_to_bottom_kk(driver, 1000, 250)

                    replies_expanded = 0
                    for _ in range(100): # 嘗試點擊回覆按鈕
                        clicked_replies = click_reply_elements(driver)
                        replies_expanded += clicked_replies
                        if clicked_replies == 0 and _ > 10: # 連續多次沒有點擊到回覆就停止
                            break
                        time.sleep(random.uniform(1, 3))
                    extract_comments(driver, post_text, person_name=name) # 傳遞人名
                    time.sleep(random.uniform(2, 4))
                    ActionChains(driver).send_keys(Keys.ESCAPE).perform() # 使用 ESC 關閉彈窗
                    time.sleep(random.uniform(2, 3))
                else:
                    scroll_down(driver, pixels=1000, interval=2) # 滾動小幅度

                ActionChains(driver).send_keys(Keys.ESCAPE).perform() # 確保沒有彈窗干擾
                time.sleep(random.uniform(1, 2))

    except Exception as e:
        print(f"主要爬蟲函數發生錯誤: {e}")
    finally:
        if driver:
            driver.quit()

if __name__ == '__main__':
    crawl_facebook('葉元之')