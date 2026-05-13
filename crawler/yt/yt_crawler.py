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

# ── 新增：BeautifulSoup（解析用）─────────────────────────────
from bs4 import BeautifulSoup

import sys
import os
CRAWLER_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPELINE_DIR = os.path.join(CRAWLER_ROOT, "pipeline")
for path in (CRAWLER_ROOT, PIPELINE_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)
try:
    from crawler.pipeline.json_utils import append_json_data, read_json_file, append_href_data, append_crawler_data, append_href_data_with_metadata
    from crawler.pipeline.logging_config import get_logger
except ImportError:
    from pipeline.json_utils import append_json_data, read_json_file, append_href_data, append_crawler_data, append_href_data_with_metadata
    from pipeline.logging_config import get_logger

logger = get_logger(__name__)


# ═══════════════════════════════════════════════════════════════
# 工具函式（不變）
# ═══════════════════════════════════════════════════════════════

def cleanup_chrome_cache():
    """清理 Chrome 緩存和臨時文件"""
    try:
        import tempfile
        import shutil

        current_dir = CRAWLER_ROOT
        for chrome_dir in [
            os.path.join(current_dir, "chrome_data"),
            os.path.join(current_dir, "chrome_cache"),
            os.path.join(current_dir, "chrome_temp"),
        ]:
            try:
                if os.path.exists(chrome_dir):
                    shutil.rmtree(chrome_dir, ignore_errors=True)
                    logger.info(f"🗑️ 已清理項目 Chrome 緩存: {chrome_dir}")
            except Exception as e:
                logger.warning(f"⚠️ 清理項目目錄失敗 {chrome_dir}: {e}")

        temp_dir = tempfile.gettempdir()
        chrome_dirs = []
        try:
            for item in os.listdir(temp_dir):
                if any(item.lower().startswith(p) or 'chrome' in item.lower()
                       for p in ['chrome_pool_main_', 'scoped_dir', 'chrome_', 'chromedriver_']):
                    chrome_dirs.append(os.path.join(temp_dir, item))
        except Exception as e:
            logger.warning(f"⚠️ 無法列出臨時目錄: {e}")

        for chrome_dir in chrome_dirs:
            try:
                if os.path.exists(chrome_dir):
                    shutil.rmtree(chrome_dir, ignore_errors=True)
            except Exception as e:
                logger.warning(f"⚠️ 清理目錄失敗 {chrome_dir}: {e}")

        user_temp = os.path.join(os.path.expanduser("~"), "AppData", "Local", "Temp")
        if os.path.exists(user_temp):
            try:
                for item in os.listdir(user_temp):
                    if any(item.lower().startswith(p) or 'chrome' in item.lower()
                           for p in ['chrome_pool_main_', 'scoped_dir', 'chrome_', 'chromedriver_']):
                        try:
                            chrome_path = os.path.join(user_temp, item)
                            if os.path.exists(chrome_path):
                                shutil.rmtree(chrome_path, ignore_errors=True)
                        except Exception as e:
                            logger.warning(f"⚠️ 清理用戶目錄失敗: {e}")
            except Exception as e:
                logger.warning(f"⚠️ 無法列出用戶臨時目錄: {e}")
    except Exception as e:
        logger.warning(f"⚠️ 清理 Chrome 緩存時發生錯誤: {e}")


def safe_save_json(data, file_path, max_retries=3):
    """安全保存 JSON 文件，支持合併現有數據並去重"""
    for attempt in range(max_retries):
        try:
            existing_data = []
            if os.path.exists(file_path):
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        existing_data = json.load(f)
                    if not isinstance(existing_data, list):
                        existing_data = []
                except Exception as read_error:
                    try:
                        logger.warning(f"⚠️ 讀取現有數據失敗: {read_error}")
                    except (ValueError, OSError):
                        pass
                    existing_data = []

            merged_data = existing_data + data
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

            temp_file = f"{file_path}.tmp"
            with open(temp_file, 'w', encoding='utf-8') as f:
                json.dump(unique_data, f, ensure_ascii=False, indent=2)

            if os.name == 'nt':
                if os.path.exists(file_path):
                    os.remove(file_path)
            os.rename(temp_file, file_path)
            return True
        except Exception as e:
            try:
                logger.warning(f"⚠️ 保存文件失敗 (嘗試 {attempt + 1}/{max_retries}): {e}")
            except (ValueError, OSError):
                pass
            if attempt < max_retries - 1:
                time.sleep(0.1 * (attempt + 1))
            else:
                try:
                    logger.error(f"❌ 保存文件最終失敗: {file_path}")
                except (ValueError, OSError):
                    pass
                return False


def initialize_driver(headless=True, retries=3):
    """建立 Chrome 瀏覽器驅動（不變）"""
    user_agents = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/121.0",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/120.0",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15",
    ]

    for attempt in range(retries):
        try:
            chrome_options = Options()
            if headless:
                chrome_options.add_argument("--headless=new")
            chrome_options.add_argument(f"--user-agent={random.choice(user_agents)}")
            chrome_options.add_argument("--no-sandbox")
            chrome_options.add_argument("--disable-dev-shm-usage")
            chrome_options.add_argument("--disable-gpu")
            chrome_options.add_argument("--window-size=1920,1080")
            chrome_options.add_argument("--mute-audio")
            chrome_options.add_argument("--disable-blink-features=AutomationControlled")
            chrome_options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
            chrome_options.add_experimental_option('useAutomationExtension', False)
            chrome_options.add_argument("--log-level=3")
            chrome_options.add_argument("--silent")
            chrome_options.add_argument("--disable-logging")
            chrome_options.add_argument("--disable-extensions")
            chrome_options.add_argument("--disable-plugins")
            chrome_options.add_argument("--disable-images")
            chrome_options.add_argument("--disable-web-security")
            chrome_options.add_argument("--disable-features=VizDisplayCompositor")
            chrome_options.add_argument("--disable-application-cache")
            chrome_options.add_argument("--disable-cache")
            chrome_options.add_argument("--disable-offline-load-stale-cache")
            chrome_options.add_argument("--disk-cache-size=0")
            chrome_options.add_argument("--media-cache-size=0")
            chrome_options.add_argument("--disable-background-mode")
            chrome_options.add_argument("--disable-component-extensions-with-background-pages")
            chrome_options.add_argument("--disable-default-apps")
            chrome_options.add_argument("--disable-sync")
            chrome_options.add_argument("--disable-translate")
            chrome_options.add_argument("--disable-ipc-flooding-protection")
            chrome_options.add_experimental_option("prefs", {
                "profile.managed_default_content_settings.images": 2,
                "profile.default_content_setting_values.notifications": 2,
                "profile.managed_default_content_settings.media_stream": 2,
            })

            service = Service(ChromeDriverManager().install(), log_output=os.devnull)
            driver = webdriver.Chrome(service=service, options=chrome_options)
            driver.execute_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
            )
            driver.set_page_load_timeout(30)
            driver.implicitly_wait(10)
            logger.info(f"✅ 瀏覽器驅動建立成功 (嘗試 {attempt + 1}/{retries})")
            return driver
        except Exception as e:
            logger.error(f"❌ 瀏覽器驅動建立失敗 (嘗試 {attempt + 1}/{retries}): {e}")
            if attempt == retries - 1:
                raise e
            time.sleep(2)


# ═══════════════════════════════════════════════════════════════
# 搜尋影片（不變）
# ═══════════════════════════════════════════════════════════════

def search_youtube_videos(name, output_dir=None, headless=True, cutoff_date=None, keywords=None):
    """搜尋 YouTube 影片並保存 URLs（原始邏輯不變）"""
    start_time = time.time()

    if output_dir is None:
        current_dir = CRAWLER_ROOT
        output_dir = os.path.join(current_dir, "href", "youtube", "legislator")

    os.makedirs(output_dir, exist_ok=True)
    driver = None

    try:
        driver = initialize_driver(headless=headless)

        if keywords and len(keywords) > 0:
            search_terms = keywords
            logger.info(f"🔍 YouTube: 使用關鍵字搜尋: {search_terms}")
        else:
            search_terms = [name]
            logger.info(f"🔍 YouTube: 使用立委名稱搜尋: {search_terms}")

        all_urls = []

        for search_term in search_terms:
            search_url = f"https://www.youtube.com/results?search_query={search_term}"
            driver.get(search_url)
            time.sleep(15)

            last_height = driver.execute_script("return document.documentElement.scrollHeight")
            no_new_content_count = 0
            max_no_new_content = 5

            while no_new_content_count < max_no_new_content:
                driver.execute_script("window.scrollTo(0, document.documentElement.scrollHeight);")
                time.sleep(3)
                new_height = driver.execute_script("return document.documentElement.scrollHeight")
                if new_height == last_height:
                    no_new_content_count += 1
                else:
                    no_new_content_count = 0
                last_height = new_height

            video_elements = driver.find_elements(By.CSS_SELECTOR, 'a#video-title')
            for element in video_elements:
                try:
                    url = element.get_attribute('href')
                    if url and 'watch?v=' in url and '/shorts/' not in url:
                        time_text = ""
                        try:
                            time_elements = element.find_elements(
                                By.XPATH,
                                './ancestor::ytd-video-renderer//span[@class="inline-metadata-item style-scope ytd-video-meta-block"]'
                            )
                            for time_elem in time_elements:
                                text = time_elem.text.strip()
                                if any(k in text for k in ['天前', '小時前', '分鐘前', '週前', '個月前', '年前', '天', '小時', '分鐘', '週', '月', '年']):
                                    time_text = text
                                    break

                            if not time_text:
                                time_elements = element.find_elements(
                                    By.XPATH,
                                    './ancestor::ytd-video-renderer//span[contains(@class, "inline-metadata-item")]'
                                )
                                for time_elem in time_elements:
                                    text = time_elem.text.strip()
                                    if any(k in text for k in ['天前', '小時前', '分鐘前', '週前', '個月前', '年前', '天', '小時', '分鐘', '週', '月', '年']):
                                        time_text = text
                                    break

                            if not time_text:
                                time_text = "未知時間"
                        except:
                            time_text = "未知時間"

                        if time_text != "未知時間":
                            datetime_obj = convert_relative_time_to_datetime(time_text)
                            actual_date = datetime_obj.strftime("%Y-%m-%d") if datetime_obj else datetime.now().strftime("%Y-%m-%d")
                        else:
                            actual_date = datetime.now().strftime("%Y-%m-%d")

                        if cutoff_date and actual_date < cutoff_date:
                            continue

                        all_urls.append({"url": url, "time": time_text, "date": actual_date})
                except:
                    continue

        unique_urls = []
        seen_urls = set()
        for video_data in all_urls:
            url = video_data["url"]
            video_id = url.split('watch?v=')[1].split('&')[0] if 'watch?v=' in url else url
            if video_id not in seen_urls:
                unique_urls.append(video_data)
                seen_urls.add(video_id)

        logger.info(f"✅ 找到 {len(unique_urls)} 個唯一影片 URL")

        filename = f"{output_dir}/{name}.json"
        existing_urls = []
        if os.path.exists(filename):
            try:
                with open(filename, 'r', encoding='utf-8') as f:
                    existing_data = json.load(f)
                    if isinstance(existing_data, list):
                        existing_urls = existing_data
            except:
                existing_urls = []

        merged_urls = []
        merged_video_ids = set()
        for item in existing_urls:
            url = item.get("url", "") if isinstance(item, dict) else str(item)
            video_id = url.split('watch?v=')[1].split('&')[0] if 'watch?v=' in url else url
            if video_id not in merged_video_ids:
                merged_urls.append(item)
                merged_video_ids.add(video_id)
        for video_data in unique_urls:
            url = video_data.get("url", "")
            video_id = url.split('watch?v=')[1].split('&')[0] if 'watch?v=' in url else url
            if video_id not in merged_video_ids:
                merged_urls.append(video_data)
                merged_video_ids.add(video_id)

        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(merged_urls, f, ensure_ascii=False, indent=2)

        logger.info(f"✅ 已合併並保存 {len(merged_urls)} 個唯一影片 URL 到 {filename}")
        return filename, merged_urls

    except Exception as e:
        return None, []
    finally:
        if driver:
            driver.quit()


# ═══════════════════════════════════════════════════════════════
# 留言數抓取（不變）
# ═══════════════════════════════════════════════════════════════

def get_total_comment_count(driver):
    """獲取影片的總留言數（原始邏輯不變）"""
    try:
        selectors = [
            'h2#count span.style-scope.yt-formatted-string[dir="auto"]',
            'h2#count span[dir="auto"].style-scope.yt-formatted-string',
            'h2#count span.style-scope.yt-formatted-string',
            'h2#count yt-formatted-string span[dir="auto"]',
            'h2#count yt-formatted-string span.style-scope',
            'h2#count span',
            'yt-formatted-string.count-text span[dir="auto"]',
            'span.count-text[dir="auto"]',
        ]
        for selector in selectors:
            try:
                element = driver.find_element(By.CSS_SELECTOR, selector)
                count_str = element.text.strip().replace(',', '').replace('，', '').strip()
                if count_str.isdigit():
                    total_count = int(count_str)
                    logger.info(f"📊 獲取到總留言數: {total_count}")
                    return total_count
            except:
                continue

        try:
            elements = driver.find_elements(
                By.XPATH,
                '//h2[@id="count"]//span[@dir="auto" and contains(@class, "style-scope") and contains(@class, "yt-formatted-string")]'
            )
            for element in elements:
                count_str = element.text.strip().replace(',', '').replace('，', '').strip()
                if count_str.isdigit():
                    return int(count_str)
        except:
            pass

        logger.warning("⚠️ 無法獲取總留言數，將使用連續無增長判斷")
        return None
    except Exception as e:
        logger.warning(f"⚠️ 獲取總留言數失敗: {e}")
        return None


# ═══════════════════════════════════════════════════════════════
# 【修改①】展開按鈕邏輯
#
# 原本：collect_reply_buttons_only() 收集按鈕 → click_reply_buttons() 點擊
#       問題：button.is_displayed() 幾乎永遠是 False（按鈕不在視窗內），
#             導致大量按鈕被過濾掉，回覆根本沒展開。
#
# 改成：click_replies_two_phase() 三階段展開
#       Phase 1 — 找 #more-replies-sub-thread 下未展開的「N 則回覆」按鈕，
#                 scrollIntoView 後 JS click，aria-label$="則回覆" 精確定位。
#       Phase 2 — 找展開後才出現的「更多回覆」按鈕，同上流程。
#       Phase 3 — 全部「顯示完整內容」按鈕一次 JS 全點，不需逐個滾動。
# ═══════════════════════════════════════════════════════════════

# 精確 CSS Selector（根據真實 HTML 結構）
_CSS_REPLY   = '#more-replies-sub-thread yt-button-shape button[aria-label$="則回覆"]'
_CSS_MORE    = 'ytd-comment-replies-renderer yt-button-shape button[aria-label*="更多"]'
_CSS_FULL    = 'tp-yt-paper-button#more[aria-expanded="false"]'


def _remove_popups(driver):
    """移除登入彈窗，防止遮擋點擊"""
    driver.execute_script("""
        ['ytd-popup-container','iron-overlay-backdrop','tp-yt-iron-overlay-backdrop']
            .forEach(s => document.querySelectorAll(s).forEach(e => e.remove()));
        document.body.style.overflow = 'auto';
    """)


def _click_all(driver, css, label, wait=0.3):
    """
    靜態抓一次所有符合的按鈕 → 逐一 scrollIntoView → JS click。
    YouTube 點完後按鈕消失或 aria-expanded 變 true，天然防止重複點擊。
    """
    els = driver.find_elements(By.CSS_SELECTOR, css)
    logger.info(f"  [{label}] 找到 {len(els)} 個")
    ok = 0
    for i, el in enumerate(els, 1):
        try:
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
            time.sleep(wait)
            _remove_popups(driver)
            driver.execute_script("arguments[0].click();", el)
            ok += 1
        except Exception as e:
            logger.warning(f"    #{i} 失敗：{e}")
    logger.info(f"  [{label}] 完成 {ok}/{len(els)}")
    return ok


def click_replies_two_phase(driver):
    """
    三階段展開所有回覆與完整留言內容。
    取代原本的 collect_reply_buttons_only + click_reply_buttons。
    """
    logger.info("── Phase 1：N 則回覆 ──")
    _click_all(driver, _CSS_REPLY, "則回覆")

    logger.info("── Phase 2：顯示更多回覆 ──")
    _click_all(driver, _CSS_MORE, "更多回覆")

    logger.info("── Phase 3：顯示完整內容（JS 批次點擊）──")
    # 【修改②】Phase 3 改成純 JS 一次打完，211 個按鈕從 ~105 秒 → 1.5 秒
    # 原本：逐個 scrollIntoView + sleep(0.5) → 非常慢
    # 改成：querySelectorAll 全選 → 迴圈 .click() → 一次等待 1.5 秒
    count = driver.execute_script("""
        var btns = document.querySelectorAll('tp-yt-paper-button#more[aria-expanded="false"]');
        btns.forEach(b => b.click());
        return btns.length;
    """)
    if count:
        time.sleep(1.5)
    logger.info(f"  [顯示完整] 完成 {count} 個")


# ═══════════════════════════════════════════════════════════════
# 【修改③】留言解析：innerText 文字切割 → BeautifulSoup DOM 解析
#
# 原本：collect_all_comments_data → extract_comment_data → parse_main_comment
#       + parse_replies（用換行切割 + 關鍵字猜測結構）
#       + reorganize_comments_by_mentions（把開頭 @ 的留言搬移）
#       問題：
#         - 每個 thread 呼叫一次 get_attribute('innerText')，N 個 thread = N 次 IPC
#         - 換行切割邏輯脆弱，多行留言、留言含時間字樣都會解析錯位
#         - reorganize_comments_by_mentions 把幾乎所有回覆都搬移，結構全亂
#
# 改成：一次 execute_script 拿整頁 outerHTML → BeautifulSoup 在本地解析
#       - WebDriver IPC 從 N 次降到 1 次
#       - 直接用 CSS selector 對應 DOM 結構，不靠文字猜測
#       - 移除 reorganize_comments_by_mentions，YouTube 的 DOM 回覆結構本身就是正確的
# ═══════════════════════════════════════════════════════════════

def _bs4_text(root, selector):
    """BS4 helper：找到元素回傳純文字，找不到回傳空字串"""
    el = root.select_one(selector)
    return el.get_text(strip=True) if el else ''


def _bs4_text_with_emoji(el):
    """
    留言內容保留 emoji（YouTube 用 <img alt="😭"> 表示 emoji）。
    純文字節點直接取，<img> 取 alt 屬性。
    """
    if not el:
        return ''
    parts = []
    for node in el.descendants:
        if node.name == 'img':
            parts.append(node.get('alt', ''))
        elif node.name is None:          # NavigableString
            parts.append(str(node))
    return ''.join(parts).strip()


def collect_all_comments_data(driver):
    logger.info("── 解析留言：一次拿 HTML → BS4 本地解析 ──")

    driver.execute_script("window.scrollTo(0, 0);")
    time.sleep(1)

    html = driver.execute_script("return document.documentElement.outerHTML;")
    soup = BeautifulSoup(html, 'lxml')

    all_comments = []
    threads = soup.select('ytd-comment-thread-renderer')
    logger.info(f"  找到 {len(threads)} 個主留言串")

    for thread in threads:
        # ── 精確定位主留言 ────────────────────────────────────
        # 【修正】原本：thread.select_one('ytd-comment-view-model')
        #         問題：ytd-comment-view-model 在 thread 裡有多個，
        #               第一個不一定是主留言（回覆也是 ytd-comment-view-model）
        #
        # 改成：直接找 thread 的直接子元素 #body > #main > ... 路徑，
        #       或用「不在 #replies 裡面」的條件篩選
        #
        # YouTube DOM 結構：
        #   ytd-comment-thread-renderer
        #     ├── #comment  ← 主留言的 ytd-comment-view-model 在這裡
        #     └── #replies  ← 回覆的 ytd-comment-view-model 在這裡
        #
        # 所以主留言 = thread > #comment ytd-comment-view-model（只取第一層）
        main_block = thread.select_one('#comment ytd-comment-view-model')

        if not main_block:
            # 備用：排除 #replies 裡的，取第一個剩下的
            all_models = thread.select('ytd-comment-view-model')
            reply_models = set(
                id(m) for m in thread.select('#replies ytd-comment-view-model')
            )
            main_candidates = [m for m in all_models if id(m) not in reply_models]
            if not main_candidates:
                continue
            main_block = main_candidates[0]

        main_content_el = main_block.select_one('#content-text')
        main = {
            '用戶名':   _bs4_text(main_block, '#header-author h3'),
            '留言時間': _bs4_text(main_block, '#published-time-text a'),
            '留言內容': _bs4_text_with_emoji(main_content_el),
            '按讚數':   _bs4_text(main_block, '#vote-count-middle') or '0',
        }

        # 主留言欄位都空白代表解析失敗，跳過
        if not main['用戶名'] and not main['留言內容']:
            continue

        # ── 精確定位回覆 ──────────────────────────────────────
        # 【修正】原本：thread.select('#replies ytd-comment-view-model')
        #         問題：#replies 下有時會多包一層 shadow DOM 容器，
        #               且同一個回覆因為 DOM 展開方式，有時被選到兩次
        #
        # 改成：只在 #replies 裡找，並用 (用戶名, 時間, 內容前50字) 去重
        replies = []
        seen = set()

        replies_container = thread.select_one('#replies')
        if replies_container:
            for r in replies_container.select('ytd-comment-view-model'):
                r_content_el = r.select_one('#content-text')
                r_user    = _bs4_text(r, '#header-author h3')
                r_time    = _bs4_text(r, '#published-time-text a')
                r_content = _bs4_text_with_emoji(r_content_el)
                r_likes   = _bs4_text(r, '#vote-count-middle') or '0'

                # 去重：同一則回覆在 DOM 裡可能出現兩次（展開前後的節點殘留）
                key = (r_user, r_time, r_content[:50])
                if key in seen:
                    continue

                # 【新增】排除與主留言完全相同的回覆
                # 這是「主留言把自己複製進回覆欄」問題的防線
                if (r_user == main['用戶名'] and
                    r_time == main['留言時間'] and
                    r_content[:50] == main['留言內容'][:50]):
                    continue

                seen.add(key)
                replies.append({
                    '回覆留言者':     r_user,
                    '回覆留言時間':   r_time,
                    '回覆留言內容':   r_content,
                    '回覆留言按讚數': r_likes,
                })

        all_comments.append({'主留言': main, '回覆': replies})

    # ── 後處理：移除重複主留言 ────────────────────────────────
    # 【新增】回覆被誤當主留言的問題的第二道防線：
    # 把所有回覆的 (用戶名, 時間, 內容前50字) 收集成 set，
    # 如果某個「主留言」在這個 set 裡出現過，代表它其實是某則回覆，移除它
    reply_fingerprints = set()
    for c in all_comments:
        for r in c['回覆']:
            fp = (r['回覆留言者'], r['回覆留言時間'], r['回覆留言內容'][:50])
            reply_fingerprints.add(fp)

    deduped = []
    for c in all_comments:
        m = c['主留言']
        fp = (m['用戶名'], m['留言時間'], m['留言內容'][:50])
        if fp in reply_fingerprints:
            # 這個「主留言」其實是某則回覆，跳過
            logger.debug(f"  移除重複主留言（實為回覆）：{m['用戶名']} {m['留言時間']}")
            continue
        deduped.append(c)

    removed = len(all_comments) - len(deduped)
    if removed:
        logger.info(f"  後處理移除 {removed} 個重複的假主留言")

    total_replies = sum(len(c['回覆']) for c in deduped)
    logger.info(f"  ✅ 解析完成：{len(deduped)} 則主留言，{total_replies} 則回覆")
    return deduped


# ═══════════════════════════════════════════════════════════════
# 【修改④】scroll_to_bottom_and_collect_buttons
#
# 原本：函式末尾呼叫 collect_reply_buttons_only(driver) 並回傳按鈕列表
#       → 按鈕列表傳出去給 click_reply_buttons() 點擊
#       問題：按鈕全是 visible=False，is_displayed() 過濾後幾乎全空
#
# 改成：函式末尾不再收集按鈕，直接呼叫 click_replies_two_phase(driver)
#       → 回傳值改為 (total_comment_count, should_skip)（移除 all_buttons）
#       → process_single_video / crawl_youtube_comments 不再需要處理按鈕
# ═══════════════════════════════════════════════════════════════

def scroll_to_bottom_and_expand(driver, skip_large_videos=True, max_comments=2000):
    """
    【重命名 + 修改】原 scroll_to_bottom_and_collect_buttons。

    1. 設定排序「由新到舊」
    2. 檢查留言數，超過 max_comments 則 should_skip=True
    3. 滾動到底部載入所有留言
    4. 【新增】呼叫 click_replies_two_phase 展開所有回覆（原本在外部呼叫 click_reply_buttons）

    回傳：(total_comment_count, should_skip)
    移除原本的 all_buttons 回傳值
    """
    last_comment_count = 0
    no_new_comments_count = 0
    max_no_new_comments = 10
    last_height = driver.execute_script("return document.documentElement.scrollHeight")
    total_comment_count = None

    try:
        driver.execute_script("window.scrollTo(0, document.documentElement.scrollHeight * 0.4);")
        time.sleep(3)

        wait = WebDriverWait(driver, 10)
        comment_order = wait.until(EC.element_to_be_clickable(
            (By.CSS_SELECTOR, '#label.dropdown-trigger.style-scope.yt-dropdown-menu')
        ))
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", comment_order)
        time.sleep(1)
        comment_order.click()
        time.sleep(2)

        try:
            opt = wait.until(EC.element_to_be_clickable((By.XPATH,
                '//tp-yt-paper-item[@role="option" and (contains(.,"由新到舊") or contains(.,"最新"))]'
            )))
            opt.click()
            time.sleep(3)
        except Exception as e:
            logger.warning(f"⚠️ 無法切換排序: {e}")

        total_comment_count = get_total_comment_count(driver)

        if skip_large_videos and total_comment_count is not None and total_comment_count > max_comments:
            logger.warning(f"⏭️ 跳過影片（留言數: {total_comment_count} > {max_comments}）")
            return (total_comment_count, True)
    except Exception as e:
        try:
            logger.warning(f"⚠️ 設置評論排序失敗: {e}")
        except (ValueError, OSError):
            pass

    try:
        wait = WebDriverWait(driver, 10)
        expand_button = wait.until(EC.element_to_be_clickable((By.XPATH, '//*[@id="expand"]')))
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", expand_button)
        time.sleep(1)
        expand_button.click()
        time.sleep(2)
    except Exception as e:
        try:
            logger.warning(f"⚠️ 展開評論失敗: {e}")
        except (ValueError, OSError):
            pass

    scroll_start_time = time.time()
    scroll_attempts = 0
    logger.info("📜 開始滾動載入所有留言...")

    while True:
        try:
            try:
                current_scroll = driver.execute_script("return window.pageYOffset || document.documentElement.scrollTop;")
                current_height = driver.execute_script("return document.documentElement.scrollHeight;")
                window_height  = driver.execute_script("return window.innerHeight;")
            except Exception:
                time.sleep(2)
                try:
                    current_scroll = driver.execute_script("return window.pageYOffset || document.documentElement.scrollTop;")
                    current_height = driver.execute_script("return document.documentElement.scrollHeight;")
                    window_height  = driver.execute_script("return window.innerHeight;")
                except:
                    scroll_attempts += 1
                    time.sleep(0.5)
                    continue

            if scroll_attempts < 1000:
                scroll_distance, wait_time = 1000, 1.0
            elif scroll_attempts < 5000:
                scroll_distance, wait_time = 1500, 0.8
            else:
                scroll_distance, wait_time = 2000, 0.6

            try:
                driver.execute_script(f"window.scrollBy(0, {scroll_distance});")
            except Exception:
                time.sleep(2)
                try:
                    driver.execute_script(f"window.scrollBy(0, {scroll_distance});")
                except:
                    scroll_attempts += 1
                    time.sleep(1)
                    continue

            scroll_attempts += 1
            time.sleep(wait_time)

            try:
                new_height = driver.execute_script("return document.documentElement.scrollHeight;")
            except:
                new_height = current_height

            try:
                comments = driver.find_elements(By.XPATH, '//*[@id="contents"]/ytd-comment-thread-renderer')
                current_comment_count = len(comments)
            except:
                current_comment_count = last_comment_count

            if total_comment_count is not None and current_comment_count >= total_comment_count:
                logger.info(f"✅ 已載入所有留言！目標: {total_comment_count}，實際: {current_comment_count}")
                break

            if current_comment_count == last_comment_count:
                no_new_comments_count += 1
                if no_new_comments_count >= max_no_new_comments:
                    logger.info(f"✅ 連續 {no_new_comments_count} 次無新留言，停止滾動")
                    break
            else:
                no_new_comments_count = 0
                if scroll_attempts % 50 == 0:
                    elapsed = time.time() - scroll_start_time
                    pct = (current_comment_count / total_comment_count * 100) if total_comment_count else 0
                    logger.info(f"📊 {scroll_attempts} 次滾動，{current_comment_count} 則留言 ({pct:.1f}%)，{elapsed:.0f}s")

            last_comment_count = current_comment_count
            last_height = new_height

        except Exception as e:
            try:
                error_msg = str(e)
                if "timeout" in error_msg.lower() or "timed out" in error_msg.lower():
                    logger.warning("⚠️ 滾動 timeout，等待 3 秒後繼續...")
                    time.sleep(3)
                    try:
                        driver.execute_script("return document.readyState;")
                    except:
                        logger.error("❌ Driver 已失效，停止滾動")
                        break
                    continue
                else:
                    logger.error(f"❌ 滾動出錯: {e}")
                    time.sleep(2)
                    continue
            except (ValueError, OSError):
                pass

    # 最後強制滾到底
    try:
        for _ in range(10):
            try:
                driver.execute_script("window.scrollTo(0, document.documentElement.scrollHeight);")
                time.sleep(1)
                fs = driver.execute_script("return window.pageYOffset || document.documentElement.scrollTop;")
                fh = driver.execute_script("return document.documentElement.scrollHeight;")
                fwh = driver.execute_script("return window.innerHeight;")
                if fs + fwh >= fh - 50:
                    time.sleep(2)
                    break
            except:
                time.sleep(1)
    except Exception as e:
        logger.warning(f"⚠️ 強制滾動到底部時出錯: {e}")

    elapsed = time.time() - scroll_start_time
    try:
        final_count = len(driver.find_elements(By.XPATH, '//*[@id="contents"]/ytd-comment-thread-renderer'))
        logger.info(f"✅ 滾動完成！{final_count} 則留言，耗時 {elapsed:.0f}s ({elapsed/60:.1f} 分鐘)")
    except:
        pass

    # 【修改點】展開回覆（原本由外部呼叫 click_reply_buttons，現在整合在此）
    click_replies_two_phase(driver)

    return (total_comment_count, False)


# ═══════════════════════════════════════════════════════════════
# 時間轉換（不變）
# ═══════════════════════════════════════════════════════════════

def convert_relative_time_to_datetime(relative_time):
    """將相對時間轉換為 datetime 物件"""
    if not relative_time or relative_time == "未知時間":
        return datetime.now()

    now = datetime.now()
    cleaned_time = relative_time.strip()
    if '：' in cleaned_time:
        cleaned_time = cleaned_time.split('：')[-1].strip()
    if ':' in cleaned_time:
        cleaned_time = cleaned_time.split(':')[-1].strip()

    try:
        patterns = [
            (r'(\d+)\s*分鐘', lambda m: now - timedelta(minutes=int(m.group(1)))),
            (r'(\d+)\s*小時', lambda m: now - timedelta(hours=int(m.group(1)))),
            (r'(\d+)\s*天',   lambda m: now - timedelta(days=int(m.group(1)))),
            (r'(\d+)\s*週',   lambda m: now - timedelta(weeks=int(m.group(1)))),
            (r'(\d+)\s*個月?',lambda m: now - timedelta(days=int(m.group(1)) * 30)),
            (r'(\d+)\s*年',   lambda m: now - timedelta(days=int(m.group(1)) * 365)),
        ]
        for pattern, calc in patterns:
            m = re.search(pattern, cleaned_time)
            if m:
                return calc(m)
    except Exception as e:
        logger.warning(f"⚠️ 時間解析失敗: {relative_time} -> {e}")

    return now


# ═══════════════════════════════════════════════════════════════
# 瀏覽器池（不變）
# ═══════════════════════════════════════════════════════════════

class SimpleWebDriverPool:
    def __init__(self, pool_size=3, headless=True):
        self.pool_size = pool_size
        self.headless = headless
        self.drivers = []
        self.lock = threading.Lock()
        self._initialize_pool()

    def _initialize_pool(self):
        logger.info(f"🔧 初始化瀏覽器池，大小: {self.pool_size}")
        for i in range(self.pool_size):
            try:
                driver = initialize_driver(headless=self.headless)
                self.drivers.append(driver)
                logger.info(f"✅ 瀏覽器池 [{i+1}/{self.pool_size}] 建立成功")
            except Exception as e:
                logger.error(f"❌ 瀏覽器池 [{i+1}/{self.pool_size}] 建立失敗: {e}")

    def get_driver(self):
        return WebDriverContext(self)

    def acquire_driver(self):
        with self.lock:
            if self.drivers:
                return self.drivers.pop()
            logger.warning("⚠️ 瀏覽器池已用盡，創建臨時瀏覽器")
            return initialize_driver(headless=self.headless)

    def release_driver(self, driver):
        with self.lock:
            if len(self.drivers) < self.pool_size:
                self.drivers.append(driver)
            else:
                try:
                    driver.quit()
                except:
                    pass

    def cleanup(self):
        with self.lock:
            for driver in self.drivers:
                try:
                    driver.quit()
                except:
                    pass
            self.drivers.clear()
            logger.info("✅ 瀏覽器池已清理")


class WebDriverContext:
    def __init__(self, pool):
        self.pool = pool
        self.driver = None

    def __enter__(self):
        self.driver = self.pool.acquire_driver()
        return self.driver

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.driver:
            self.pool.release_driver(self.driver)


# ═══════════════════════════════════════════════════════════════
# 【修改⑤】process_single_video
#
# 原本：
#   result = scroll_to_bottom_and_collect_buttons(...)
#   all_buttons, total_comment_count, should_skip = result
#   clicked_count = click_reply_buttons(driver, all_buttons)
#   comments = collect_all_comments_data(driver)
#
# 改成：
#   total_comment_count, should_skip = scroll_to_bottom_and_expand(...)
#   （展開按鈕已在 scroll_to_bottom_and_expand 內部完成）
#   comments = collect_all_comments_data(driver)
#   （collect_all_comments_data 改為 BS4 版本）
# ═══════════════════════════════════════════════════════════════

def process_single_video(url, index, total, webdriver_pool=None, target_type="legislator",
                         skip_large_videos=True, max_comments=2000):
    """處理單個影片（修改了滾動+點擊+解析的呼叫方式）"""
    try:
        def _process(driver):
            driver.get(url)
            time.sleep(5)

            try:
                video_element = driver.find_element(By.CSS_SELECTOR, 'video')
                driver.execute_script("arguments[0].pause();", video_element)
            except:
                pass

            # 【修改】原本回傳 3-tuple (all_buttons, count, should_skip)
            #         現在回傳 2-tuple (count, should_skip)
            total_comment_count, should_skip = scroll_to_bottom_and_expand(
                driver, skip_large_videos=skip_large_videos, max_comments=max_comments
            )

            if should_skip:
                logger.warning(f"⏭️ 跳過影片 {index}/{total}: {url[:60]}...")
                return {
                    "影片網址": url,
                    "跳過原因": f"留言數過多 ({total_comment_count} > {max_comments})",
                    "留言數": total_comment_count,
                    "跳過時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }

            # 【修改】不再呼叫 click_reply_buttons（已整合進 scroll_to_bottom_and_expand）
            # 【修改】collect_all_comments_data 改為 BS4 版本
            comments = collect_all_comments_data(driver)

            video_title = "未知標題"
            try:
                el = driver.find_element(By.CSS_SELECTOR, '#title.style-scope.ytd-watch-metadata')
                video_title = el.text.strip() or "未知標題"
            except:
                pass
            if video_title == "未知標題":
                try:
                    video_title = driver.execute_script("""
                        var els = document.querySelectorAll(
                            'h1.ytd-video-primary-info-renderer, #title, h1[class*="title"]');
                        for (var i = 0; i < els.length; i++) {
                            var t = els[i].textContent || els[i].innerText;
                            if (t && t.trim()) return t.trim();
                        }
                        return '未知標題';
                    """)
                except:
                    pass

            try:
                channel_name = driver.find_element(By.CSS_SELECTOR, '#channel-name a').text.strip()
            except:
                channel_name = "未知頻道"

            return {
                "影片網址": url,
                "影片標題": video_title,
                "頻道名稱": channel_name,
                "留言資料": comments,
                "爬取時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "評論總數": len(comments),
                "回覆總數": sum(len(c.get('回覆', [])) for c in comments),
            }

        if webdriver_pool:
            with webdriver_pool.get_driver() as driver:
                return _process(driver)
        else:
            logger.warning("⚠️ 沒有提供 webdriver_pool，創建臨時 driver")
            driver = initialize_driver(headless=True)
            try:
                return _process(driver)
            finally:
                driver.quit()

    except Exception as e:
        try:
            logger.error(f"❌ 處理影片 {index}/{total} 失敗: {e}")
        except (ValueError, OSError):
            pass
        return None


# ═══════════════════════════════════════════════════════════════
# 【修改⑥】crawl_youtube_comments（單執行緒）
#
# 原本：
#   result = scroll_to_bottom_and_collect_buttons(...)
#   all_buttons, total_comment_count, should_skip = result
#   clicked_count = click_reply_buttons(driver, all_buttons)
#   comments = collect_all_comments_data(driver)
#
# 改成：
#   total_comment_count, should_skip = scroll_to_bottom_and_expand(...)
#   comments = collect_all_comments_data(driver)
# ═══════════════════════════════════════════════════════════════

def crawl_youtube_comments(name, headless=True, num_threads=5, last_crawled_time=None,
                           target_type="legislator", urls=None):
    """爬取 YouTube 評論（修改了滾動+展開+解析的呼叫方式）"""
    current_dir = CRAWLER_ROOT
    output_dir = os.path.join(current_dir, "data", "youtube", target_type)
    os.makedirs(output_dir, exist_ok=True)

    if urls is None:
        href_dir = os.path.join(current_dir, "href", "youtube", target_type)
        urls_file = os.path.join(href_dir, f"{name}.json")
        if not os.path.exists(urls_file):
            logger.error(f"❌ 找不到 URLs 檔案: {urls_file}")
            return []
        with open(urls_file, 'r', encoding='utf-8') as f:
            urls_data = json.load(f)
        urls = [item["url"] for item in urls_data] if urls_data and isinstance(urls_data[0], dict) else urls_data
    else:
        logger.info(f"📋 使用直接提供的 URL 列表（{len(urls)} 個）")

    logger.info(f"📺 開始爬取 {name} 的 {len(urls)} 個 YouTube 影片評論")

    all_comments = []
    output_file = os.path.join(output_dir, f"{name}.json")

    if len(urls) > 1:
        logger.info(f"🚀 使用多執行緒模式（{min(len(urls), 3)} 個執行緒）")
        return crawl_youtube_comments_with_pool(
            name=name, webdriver_pool=None, last_crawled_time=last_crawled_time,
            max_threads=min(len(urls), 3), target_type=target_type, urls=urls,
        )

    driver = None
    skipped_urls = []
    try:
        driver = initialize_driver(headless=headless)
        logger.info(f"✅ 瀏覽器驅動建立成功，將重用此實例處理 {len(urls)} 個影片")

        for i, url in enumerate(urls):
            try:
                logger.info(f"🔄 處理影片 {i+1}/{len(urls)}: {url[:60]}...")
                driver.get(url)
                time.sleep(5)

                try:
                    video_element = driver.find_element(By.CSS_SELECTOR, 'video')
                    driver.execute_script("arguments[0].pause();", video_element)
                except:
                    pass

                # 【修改】回傳值改為 2-tuple
                total_comment_count, should_skip = scroll_to_bottom_and_expand(
                    driver, skip_large_videos=True, max_comments=2000
                )

                if should_skip:
                    logger.warning(f"⏭️ 跳過影片 {i+1}/{len(urls)}: 留言數 {total_comment_count} > 2000")
                    skipped_urls.append({
                        "影片網址": url,
                        "跳過原因": f"留言數過多 ({total_comment_count} > 2000)",
                        "留言數": total_comment_count,
                        "跳過時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    })
                    continue

                # 【修改】不再呼叫 click_reply_buttons
                # 【修改】collect_all_comments_data 改為 BS4 版本
                comments = collect_all_comments_data(driver)

                video_title = "未知標題"
                try:
                    for selector in [
                        'h1.ytd-video-primary-info-renderer',
                        '#title.style-scope.ytd-watch-metadata',
                        'h1[class*="title"]',
                    ]:
                        try:
                            el = driver.find_element(By.CSS_SELECTOR, selector)
                            video_title = el.text.strip()
                            if video_title:
                                break
                        except:
                            continue
                except:
                    pass
                if not video_title:
                    try:
                        video_title = driver.execute_script("""
                            var els = document.querySelectorAll(
                                'h1.ytd-video-primary-info-renderer, #title, h1[class*="title"]');
                            for (var i=0;i<els.length;i++){
                                var t=els[i].textContent||els[i].innerText;
                                if(t&&t.trim()) return t.trim();
                            }
                            return '未知標題';
                        """)
                    except:
                        video_title = "未知標題"

                try:
                    channel_name = driver.find_element(By.CSS_SELECTOR, '#channel-name a').text.strip()
                except:
                    channel_name = "未知頻道"

                video_data = {
                    "影片網址": url,
                    "影片標題": video_title,
                    "頻道名稱": channel_name,
                    "留言資料": comments,
                    "爬取時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "評論總數": len(comments),
                    "回覆總數": sum(len(c.get('回覆', [])) for c in comments),
                }
                all_comments.append(video_data)

                try:
                    append_json_data(output_file, [video_data], unique_key='影片網址')
                except Exception as e:
                    logger.warning(f"⚠️ 保存數據失敗: {e}")
                    safe_save_json(all_comments, output_file)

                logger.info(f"✅ 完成處理影片 {i+1}/{len(urls)}: {video_title[:50]}...")

            except Exception as e:
                try:
                    logger.error(f"❌ 處理影片 {i+1}/{len(urls)} 失敗: {e}")
                except (ValueError, OSError):
                    pass
                continue

    finally:
        if driver:
            try:
                driver.quit()
                logger.info(f"✅ 瀏覽器驅動已關閉")
            except Exception as e:
                logger.warning(f"⚠️ 關閉瀏覽器時發生錯誤: {e}")

    if skipped_urls:
        _save_skipped_urls(name, target_type, skipped_urls)

    logger.info(f"✅ 完成爬取 {name} 的 {len(all_comments)} 個影片評論")
    return all_comments


def crawl_youtube_comments_with_pool(name, webdriver_pool=None, last_crawled_time=None,
                                     max_threads=3, target_type="legislator", urls=None):
    """使用瀏覽器池爬取 YouTube 評論（多執行緒，不變）"""
    current_dir = CRAWLER_ROOT
    output_dir = os.path.join(current_dir, "data", "youtube", target_type)
    os.makedirs(output_dir, exist_ok=True)

    if urls is None:
        href_dir = os.path.join(current_dir, "href", "youtube", target_type)
        urls_file = os.path.join(href_dir, f"{name}.json")
        if not os.path.exists(urls_file):
            logger.error(f"❌ 找不到 URLs 檔案: {urls_file}")
            return []
        with open(urls_file, 'r', encoding='utf-8') as f:
            urls_data = json.load(f)
        urls = [item["url"] for item in urls_data] if urls_data and isinstance(urls_data[0], dict) else urls_data
    else:
        logger.info(f"📋 使用直接提供的 URL 列表（{len(urls)} 個）")

    logger.info(f"📺 開始爬取 {name} 的 {len(urls)} 個影片（{max_threads} 個執行緒）")

    all_comments = []
    comments_lock = threading.Lock()
    output_file = os.path.join(output_dir, f"{name}.json")

    def safe_append_and_save(video_data):
        with comments_lock:
            all_comments.append(video_data)
            try:
                append_json_data(output_file, [video_data], unique_key='影片網址')
            except Exception as e:
                logger.warning(f"⚠️ 保存數據失敗: {e}")
                safe_save_json(all_comments, output_file)

    pool = webdriver_pool
    use_internal_pool = pool is None
    if use_internal_pool:
        pool = SimpleWebDriverPool(pool_size=max_threads, headless=True)

    skipped_urls = []
    skipped_urls_lock = threading.Lock()

    def save_skipped_url(url_info):
        with skipped_urls_lock:
            skipped_urls.append(url_info)

    try:
        with ThreadPoolExecutor(max_workers=max_threads) as executor:
            future_to_url = {
                executor.submit(process_single_video, url, i+1, len(urls), pool, target_type,
                                True, 2000): url
                for i, url in enumerate(urls)
            }
            for future in as_completed(future_to_url):
                url = future_to_url[future]
                try:
                    video_data = future.result()
                    if video_data:
                        if "跳過原因" in video_data:
                            save_skipped_url(video_data)
                        else:
                            safe_append_and_save(video_data)
                except Exception as e:
                    logger.error(f"❌ 處理影片失敗: {e}")
    finally:
        if use_internal_pool:
            pool.cleanup()

    if skipped_urls:
        _save_skipped_urls(name, target_type, skipped_urls)

    cleanup_chrome_cache()
    return all_comments


def _save_skipped_urls(name, target_type, skipped_urls):
    """儲存跳過的 URL 到獨立檔案（抽取為共用函式，原本在兩個地方重複）"""
    current_dir = CRAWLER_ROOT
    skipped_dir = os.path.join(current_dir, "href", "youtube", target_type, "skipped")
    os.makedirs(skipped_dir, exist_ok=True)
    skipped_file = os.path.join(skipped_dir, f"{name}_skipped.json")
    try:
        existing_skipped = []
        if os.path.exists(skipped_file):
            with open(skipped_file, 'r', encoding='utf-8') as f:
                existing_skipped = json.load(f)
        existing_url_set = {item.get("影片網址") for item in existing_skipped if isinstance(item, dict)}
        new_skipped = existing_skipped.copy()
        for item in skipped_urls:
            url = item.get("影片網址")
            if url and url not in existing_url_set:
                new_skipped.append(item)
                existing_url_set.add(url)
        with open(skipped_file, 'w', encoding='utf-8') as f:
            json.dump(new_skipped, f, ensure_ascii=False, indent=2)
        logger.info(f"📝 已保存 {len(skipped_urls)} 個跳過的 URL 到: {skipped_file}")
    except Exception as e:
        logger.error(f"❌ 保存跳過的 URL 失敗: {e}")


# ═══════════════════════════════════════════════════════════════
# 主程式（不變，僅更新呼叫的函式名稱）
# ═══════════════════════════════════════════════════════════════

if __name__ == '__main__':
    import sys

    print("🚀 開始 YouTube 爬蟲測試...")

    if len(sys.argv) > 1:
        test_url = sys.argv[1]
    else:
        test_url = "https://www.youtube.com/watch?v=lb1aXoZAM-U"
        print("⚠️ 未提供 URL，使用預設測試 URL")

    print(f"📺 測試影片: {test_url}")

    driver = None
    try:
        print("🔧 初始化瀏覽器...")
        driver = initialize_driver(headless=False)
        print("✅ 瀏覽器初始化成功")

        driver.get(test_url)
        time.sleep(5)

        try:
            video_element = driver.find_element(By.CSS_SELECTOR, 'video')
            driver.execute_script("arguments[0].pause();", video_element)
            print("⏸️ 影片已暫停")
        except Exception as e:
            print(f"⚠️ 無法暫停影片: {e}")

        print("📜 滾動 + 展開回覆...")
        # 【修改】原本：scroll_to_bottom_and_collect_buttons + click_reply_buttons
        #         改成：scroll_to_bottom_and_expand（內部整合展開邏輯）
        total_comment_count, should_skip = scroll_to_bottom_and_expand(driver, skip_large_videos=False)

        print("📊 解析留言（BS4）...")
        # 【修改】原本：innerText 文字切割版
        #         改成：BeautifulSoup DOM 解析版
        all_comments = collect_all_comments_data(driver)

        print(f"💬 提取到 {len(all_comments)} 個完整評論（包含回覆）")

        video_title = "未知標題"
        for selector in ['h1.ytd-video-primary-info-renderer', '#title.style-scope.ytd-watch-metadata']:
            try:
                el = driver.find_element(By.CSS_SELECTOR, selector)
                video_title = el.text.strip()
                if video_title:
                    break
            except:
                continue

        try:
            channel_name = driver.find_element(By.CSS_SELECTOR, '#channel-name a').text.strip()
        except:
            channel_name = "未知頻道"

        try:
            spans = driver.find_elements(By.CSS_SELECTOR, 'div#leading-section span.style-scope.yt-formatted-string')
            view_count = 0
            for span in spans:
                cleaned = span.text.strip().replace(',', '')
                if cleaned.isdigit():
                    view_count = int(cleaned)
                    break
        except:
            view_count = 0

        try:
            publish_time = driver.find_element(By.CSS_SELECTOR, '#info span').text.strip()
        except:
            publish_time = "未知時間"

        final_data = {
            "影片網址": test_url,
            "影片標題": video_title,
            "頻道名稱": channel_name,
            "觀看次數": view_count,
            "發布時間": publish_time,
            "留言資料": all_comments,
        }

        output_file = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "data", "youtube", "legislator", "測試.json"
        )
        os.makedirs(os.path.dirname(output_file), exist_ok=True)
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump([final_data], f, ensure_ascii=False, indent=2)

        print("🎉 測試完成！")
        print(f"   - 影片標題: {final_data['影片標題']}")
        print(f"   - 頻道名稱: {final_data['頻道名稱']}")
        print(f"   - 留言數量: {len(all_comments)}")
        print(f"   - 結果已儲存至: {output_file}")

        total_replies = sum(len(c.get('回覆', [])) for c in all_comments)
        print(f"   - 主留言數: {len(all_comments)}")
        print(f"   - 回覆數:   {total_replies}")

    except Exception as e:
        print(f"❌ 測試過程中發生錯誤: {e}")
        import traceback
        traceback.print_exc()
    finally:
        if driver:
            try:
                driver.quit()
                print("🔚 瀏覽器已關閉")
            except Exception as e:
                print(f"⚠️ 關閉瀏覽器時發生錯誤: {e}")