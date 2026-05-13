"""
Threads 爬蟲 - Pydoll 版本
使用 CDP 原生網路攔截，無 WebDriver 指紋，支援並行抓取。
"""

import asyncio
import json
import os
import random
import re
from datetime import datetime

try:
    from pydoll.browser.chromium import Chrome
    from pydoll.browser.options import ChromiumOptions
    from pydoll.constants import Key
    from pydoll.protocol.network.events import NetworkEvent, ResponseReceivedEvent
    PYDOLL_AVAILABLE = True
except ImportError:
    Key = None
    PYDOLL_AVAILABLE = False

try:
    from .thread_crawler import (
        extract_post_id_from_url,
        parse_threads_graphql_data,
    )
except ImportError:
    from crawler.threads.thread_crawler import (
        extract_post_id_from_url,
        parse_threads_graphql_data,
    )


def _extract_search_result_nodes(obj, found=None):
    """從搜尋結果 GraphQL JSON 遞迴提取貼文節點（code、username、taken_at）。
    過濾掉「建議追蹤用戶」：僅保留有 text 或 caption 的節點（貼文內容）。"""
    if found is None:
        found = []
    if isinstance(obj, dict):
        code = obj.get("code")
        user = obj.get("user")
        taken_at = obj.get("taken_at")
        has_content = "text" in obj or ("caption" in obj and obj.get("caption"))
        if code and user and taken_at is not None and has_content:
            username = user.get("username") if isinstance(user, dict) else str(user)
            if username:
                found.append({"code": code, "username": username, "taken_at": int(taken_at)})
        for v in obj.values():
            _extract_search_result_nodes(v, found)
    elif isinstance(obj, list):
        for item in obj:
            _extract_search_result_nodes(item, found)
    return found


def _extract_cursor_from_json(obj):
    """遞迴搜尋 JSON，尋找分頁用的 cursor（下一頁鑰匙）。
    Threads 留言分頁通常在 paging_info.cursor、next_max_id 等。"""
    if isinstance(obj, dict):
        if "paging_info" in obj and isinstance(obj["paging_info"], dict):
            cursor = obj["paging_info"].get("cursor")
            if cursor:
                return cursor
        cursor = obj.get("next_max_id") or obj.get("next_cursor") or obj.get("cursor")
        if cursor:
            return cursor
        for v in obj.values():
            res = _extract_cursor_from_json(v)
            if res:
                return res
    elif isinstance(obj, list):
        for item in obj:
            res = _extract_cursor_from_json(item)
            if res:
                return res
    return None


def _parse_graphql_to_post_data(captured_json_list, url, post_id):
    return parse_threads_graphql_data(captured_json_list, url, post_id)


async def search_and_collect_urls_pydoll(tab, input_name, cutoff_date=None, end_date=None, max_scrolls=50):
    """
    使用 Pydoll 完全取代 Selenium 的 URL 收集器。
    流程：搜尋 → 點擊「最近」→ 擬人化滾動 → API 攔截 + DOM 抓取 URL。
    回傳 [{"url": str, "time": str|None}, ...]
    """
    from datetime import date as date_type

    cutoff_d = None
    if cutoff_date:
        if isinstance(cutoff_date, datetime):
            cutoff_d = cutoff_date.date()
        elif isinstance(cutoff_date, date_type):
            cutoff_d = cutoff_date
        elif isinstance(cutoff_date, str) and len(cutoff_date) >= 10:
            cutoff_d = datetime.strptime(cutoff_date[:10], "%Y-%m-%d").date()

    upper_d = None
    if end_date:
        if isinstance(end_date, datetime):
            upper_d = end_date.date()
        elif isinstance(end_date, date_type):
            upper_d = end_date
        elif isinstance(end_date, str) and len(end_date) >= 10:
            upper_d = datetime.strptime(end_date[:10], "%Y-%m-%d").date()

    print(f"🔍 [Pydoll] 開始在 Threads 搜尋: {input_name}")
    print(f"📅 絕對停損日期（下限）: {cutoff_d} | 上限: {upper_d}")

    collected_posts = {}

    async def on_search_response(event):
        response = event.get("params", {}).get("response", {})
        url_res = response.get("url", "")
        if "graphql" not in url_res:
            return
        request_id = event.get("params", {}).get("requestId")
        if not request_id:
            return
        try:
            body = await tab.get_network_response_body(request_id)
            if not body:
                return
            data = json.loads(body.strip()) if isinstance(body, str) else body
            if not data:
                return
            for node in _extract_search_result_nodes(data):
                code = node.get("code")
                username = node.get("username")
                ts = node.get("taken_at")
                if not (code and username and ts):
                    continue
                post_url = f"https://www.threads.net/@{username}/post/{code}"
                try:
                    post_date = datetime.fromtimestamp(int(ts)).date()
                except (TypeError, ValueError, OSError):
                    post_date = None
                if post_url not in collected_posts or (post_date and collected_posts[post_url] is None):
                    collected_posts[post_url] = post_date
                    print(f"   📥 攔截到貼文: {post_url} (時間: {post_date})")
        except Exception:
            pass

    await tab.enable_network_events()
    await tab.on(NetworkEvent.RESPONSE_RECEIVED, on_search_response)

    await tab.go_to("https://www.threads.net/search")
    await asyncio.sleep(random.uniform(2.5, 4.5))

    print("⌨️ 模擬人類打字輸入關鍵字...")
    eval_fn = getattr(tab, "execute_script", None) or getattr(tab, "evaluate", None)
    if eval_fn:
        await eval_fn("""
            const input = document.querySelector('input[type="search"]') || document.querySelector('input[aria-label*="搜尋"], input[placeholder*="搜尋"]') || document.querySelector('input');
            if (input) { input.focus(); input.value = ''; }
        """)
    await asyncio.sleep(0.5)

    if hasattr(tab, "keyboard") and tab.keyboard:
        for char in input_name:
            await tab.keyboard.type(char)
            await asyncio.sleep(random.uniform(0.05, 0.2))
        await asyncio.sleep(0.5)
        if Key:
            await tab.keyboard.press(Key.ENTER)
        else:
            await tab.keyboard.press("Enter")
    elif eval_fn:
        safe_name = input_name.replace("\\", "\\\\").replace("'", "\\'")
        await eval_fn(f"""
            const input = document.querySelector('input');
            if (input) {{
                input.value = '{safe_name}';
                input.dispatchEvent(new Event('input', {{ bubbles: true }}));
                input.closest('form')?.requestSubmit?.();
            }}
        """)

    await asyncio.sleep(random.uniform(3.0, 5.0))

    print("🕒 嘗試點擊「最近」排序...")
    if eval_fn:
        await eval_fn("""
            const elements = Array.from(document.querySelectorAll('a, button, div[role="tab"], span'));
            const recentBtn = elements.find(el =>
                (el.textContent && (el.textContent.includes('最近') || el.textContent.includes('Recent'))) ||
                (el.getAttribute('aria-label') && (el.getAttribute('aria-label').includes('最近') || el.getAttribute('aria-label').includes('Recent')))
            );
            if (recentBtn) { recentBtn.click(); }
        """)
    await asyncio.sleep(random.uniform(3.0, 5.0))

    print("📜 開始擬人化滾動與收集...")
    try:
        last_height = await eval_fn("return document.body.scrollHeight") if eval_fn else 0
    except Exception:
        last_height = 0
    no_change_count = 0
    hit_cutoff_limit = False

    for i in range(max_scrolls):
        scroll_amount = random.randint(400, 1000)
        is_scroll_up = random.random() < 0.15
        if is_scroll_up:
            scroll_amount = -random.randint(100, 300)

        if eval_fn:
            await eval_fn(f"window.scrollBy({{top: {scroll_amount}, left: 0, behavior: 'smooth'}});")

        if random.random() < 0.7:
            await asyncio.sleep(random.uniform(1.5, 3.0))
        else:
            await asyncio.sleep(random.uniform(4.0, 7.0))

        if eval_fn:
            try:
                dom_urls = await eval_fn("""
                    (function() {
                        const base = 'https://www.threads.net';
                        const links = document.querySelectorAll('a[href*="/post/"]:not([href*="/media"])');
                        const seen = new Set();
                        const out = [];
                        links.forEach(function(a) {
                            let href = a.getAttribute('href');
                            if (!href) return;
                            if (href.startsWith('/')) href = base + href;
                            else if (!href.startsWith('http')) href = base + '/' + href;
                            if (!seen.has(href)) { seen.add(href); out.push(href); }
                        });
                        return out;
                    })()
                """)
                if dom_urls:
                    for d_url in dom_urls:
                        if d_url not in collected_posts:
                            collected_posts[d_url] = None
            except Exception:
                pass

        print(f"📊 滾動第 {i+1} 次，目前累計發現 {len(collected_posts)} 個 URL")

        if cutoff_d and not hit_cutoff_limit:
            old_count = sum(1 for d in collected_posts.values() if d and d < cutoff_d)
            if old_count >= 3:
                print(f"🛑 發現 {old_count} 篇貼文早於 {cutoff_d}，停止滾動！")
                hit_cutoff_limit = True
                break

        try:
            new_height = await eval_fn("return document.body.scrollHeight") if eval_fn else last_height
        except Exception:
            new_height = last_height
        if new_height == last_height and not is_scroll_up:
            no_change_count += 1
            if no_change_count >= 5:
                print("✅ 已到達頁面底部。")
                break
        else:
            no_change_count = 0
            last_height = new_height

    await tab.disable_network_events()

    final_urls = []
    for url, post_date in collected_posts.items():
        if cutoff_d and post_date and post_date < cutoff_d:
            continue
        if upper_d and post_date and post_date > upper_d:
            print(f"⏭️ 跳過太新的貼文: {url} ({post_date})")
            continue
        time_str = post_date.strftime("%Y-%m-%d") if post_date else None
        final_urls.append({"url": url, "time": time_str})

    print(f"✅ [Pydoll] 搜尋完成，共收集 {len(final_urls)} 個符合條件的 URL")
    return final_urls


async def _login_threads_pydoll(tab, email, password):
    login_url = "https://www.threads.net/login/?hl=zh-tw"
    await tab.go_to(login_url)
    await asyncio.sleep(random.uniform(3, 5))

    try:
        # 💡 [修正1] 優先檢查是否已經是登入狀態
        username_el = await tab.query("input[autocomplete='username']", timeout=5)
        if not username_el:
            username_el = await tab.query("input[name='username']", timeout=2)
            
        # 如果等了 7 秒還是找不到帳號輸入框，代表我們早就登入了！
        if not username_el:
            print("✅ 偵測到已保存登入狀態 (Cookies有效)，無需重複登入！")
            return

        print("🔐 尚未登入，開始自動登入流程...")
        
        # 輸入帳號
        if hasattr(username_el, "insert_text"):
            await username_el.insert_text(email)
        elif hasattr(username_el, "type_text"):
            await username_el.type_text(email)
        else:
            await username_el.click()
            if hasattr(tab, "keyboard") and tab.keyboard:
                for c in email:
                    await tab.keyboard.type(c)
                    await asyncio.sleep(random.uniform(0.05, 0.15))
        await asyncio.sleep(random.uniform(0.5, 1.5))

        # 輸入密碼
        password_el = await tab.query("input[type='password']", timeout=10)
        if password_el:
            if hasattr(password_el, "insert_text"):
                await password_el.insert_text(password)
                await asyncio.sleep(0.3)  # 💡 [修正2] 將 30 秒改為合理的 0.3 秒
            elif hasattr(password_el, "type_text"):
                await password_el.type_text(password)
            else:
                await password_el.click()
                if hasattr(tab, "keyboard") and tab.keyboard:
                    for c in password:
                        await tab.keyboard.type(c)
                        await asyncio.sleep(random.uniform(0.05, 0.15))
            
            await asyncio.sleep(random.uniform(0.8, 2.0))
            
            # 送出表單
            if Key and hasattr(tab, "keyboard") and tab.keyboard:
                await tab.keyboard.press(Key.ENTER)
            else:
                eval_fn = getattr(tab, "execute_script", None) or getattr(tab, "evaluate", None)
                if eval_fn:
                    await eval_fn(
                        "const f = document.querySelector('input[type=password]')?.closest('form');"
                        "if (f) f.requestSubmit();"
                    )
                    
        await asyncio.sleep(random.uniform(10, 15)) # 等待登入跳轉完成
        print("✅ 登入步驟執行完成")
        
    except Exception as e:
        print(f"⚠️ Threads 登入過程發生狀況 (可能是介面改變或已登入): {e}")

async def _scrape_single_post_pydoll(tab, url, max_comments_pages=10):
    """
    進化版：支援大量留言爬取。
    除了初始滾動，還會解析 GraphQL 的 cursor 進行精準翻頁；無 cursor 時提前結束。
    """
    captured_json_data = []
    post_id = extract_post_id_from_url(url)

    async def on_response(event: ResponseReceivedEvent):
        response = event.get("params", {}).get("response", {})
        url_res = response.get("url", "")
        if "graphql" not in url_res:
            return
        request_id = event.get("params", {}).get("requestId")
        if not request_id:
            return
        try:
            body = await tab.get_network_response_body(request_id)
            if not body:
                return
            if isinstance(body, str):
                body = body.strip()
                if not body:
                    return
                data = json.loads(body)
            else:
                data = body
            if data:
                captured_json_data.append(data)
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
        except Exception:
            pass

    await tab.enable_network_events()
    await tab.on(NetworkEvent.RESPONSE_RECEIVED, on_response)
    await tab.go_to(url)
    await asyncio.sleep(3)

    eval_fn = getattr(tab, "execute_script", None) or getattr(tab, "evaluate", None)
    for page in range(max_comments_pages):
        try:
            if eval_fn:
                await eval_fn("window.scrollTo(0, document.body.scrollHeight);")
        except Exception:
            pass
        await asyncio.sleep(random.uniform(2, 4))

        recent = captured_json_data[-3:] if len(captured_json_data) >= 3 else captured_json_data
        has_more = any(_extract_cursor_from_json(p) for p in recent)
        if page >= 1 and not has_more:
            break

    await tab.disable_network_events()

    if not captured_json_data:
        return None

    post_data = _parse_graphql_to_post_data(captured_json_data, url, post_id)
    main_content = (post_data.get("主貼文") or {}).get("內容", "").strip()
    return post_data if main_content else None


def _post_in_date_range(post_data, start_date, end_date):
    main_time_str = (post_data.get("主貼文") or {}).get("時間", "")
    if not main_time_str or len(main_time_str) < 10:
        return True
    try:
        post_d = datetime.strptime(main_time_str[:10], "%Y-%m-%d").date()
        if start_date:
            start_d = start_date.date() if isinstance(start_date, datetime) else start_date
            if post_d < start_d:
                return False
        if end_date:
            end_d = end_date.date() if isinstance(end_date, datetime) else end_date
            if post_d > end_d:
                return False
        return True
    except (ValueError, TypeError):
        return True


async def _crawl_batch_pydoll_async(
    post_urls,
    output_path,
    name=None,
    last_crawled_time=None,
    end_crawled_time=None,
    threads_email=None,
    threads_password=None,
    max_concurrent=3,
    max_scrolls=5,
    max_comments_pages=10,
    delay_min=5.0,
    delay_max=10.0,
    user_data_dir=None,
    headless=False,
    batch_save_size=1,
):
    current_dir = os.path.dirname(os.path.abspath(__file__))
    profile_dir = user_data_dir or os.path.join(current_dir, "chrome_profiles", "threads_pydoll")
    os.makedirs(profile_dir, exist_ok=True)
    options = ChromiumOptions()
    options.add_argument("--mute-audio")
    options.add_argument("--disable-notifications")
    options.add_argument(f"--user-data-dir={profile_dir}")
    if headless:
        options.add_argument("--headless=new")

    existing = []
    if os.path.exists(output_path):
        try:
            with open(output_path, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except Exception:
            pass

    results = list(existing)
    out_dir = os.path.dirname(output_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    debug_port = random.randint(9000, 9999)
    options.start_timeout = 30
    browser = Chrome(options=options, connection_port=debug_port)
    try:
        tab = await browser.start()
        await asyncio.sleep(2)
        if threads_email and threads_password:
            print("🔐 登入 Threads...")
            await _login_threads_pydoll(tab, threads_email, threads_password)
            print("✅ 登入完成")
        for i, url_item in enumerate(post_urls):
            url = url_item.get("url") if isinstance(url_item, dict) else url_item
            if not url or not isinstance(url, str):
                continue
            await asyncio.sleep(random.uniform(delay_min, delay_max))
            try:
                max_pages = max_comments_pages if max_comments_pages is not None else max_scrolls
                post_data = await _scrape_single_post_pydoll(tab, url, max_comments_pages=max_pages)
                if not post_data:
                    continue
                if not _post_in_date_range(post_data, last_crawled_time, end_crawled_time):
                    continue
                results.append(post_data)
                if batch_save_size:
                    with open(output_path, "w", encoding="utf-8") as f:
                        json.dump(results, f, ensure_ascii=False, indent=2)
            except Exception:
                continue
    finally:
        try:
            await browser.stop()
        except Exception:
            pass

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    return results


async def collect_threads_urls_pydoll(
    search_terms,
    cutoff_date=None,
    end_date=None,
    max_scrolls_per_search=50,
    threads_email=None,
    threads_password=None,
    user_data_dir=None,
    headless=False,
    batch_size=None,
    batch_rest_seconds=300,
):
    """
    使用 Pydoll 收集 Threads 搜尋結果 URL。
    流程：啟動瀏覽器 → 登入 → 對每個關鍵字執行「搜尋 → 點擊最近 → 擬人化滾動」→ 回傳 URL 列表。
    回傳 [{"url": str, "time": str|None}, ...]
    """
    if not PYDOLL_AVAILABLE:
        raise ImportError("請先安裝 pydoll-python: pip install pydoll-python")

    current_dir = os.path.dirname(os.path.abspath(__file__))
    profile_dir = user_data_dir or os.path.join(current_dir, "chrome_profiles", "threads_pydoll")
    os.makedirs(profile_dir, exist_ok=True)

    all_urls = []
    seen = set()
    batch_size = batch_size or len(search_terms)
    batches = [search_terms[i:i + batch_size] for i in range(0, len(search_terms), batch_size)]

    for batch_idx, batch_terms in enumerate(batches):
        options = ChromiumOptions()
        options.add_argument("--mute-audio")
        options.add_argument("--disable-notifications")
        options.add_argument(f"--user-data-dir={profile_dir}")
        options.start_timeout = 30
        debug_port = random.randint(9000, 9999)
        if headless:
            options.add_argument("--headless=new")

        browser = Chrome(options=options, connection_port=debug_port)
        try:
            tab = await browser.start()
            await asyncio.sleep(2)
            if threads_email and threads_password:
                print("🔐 登入 Threads...")
                await _login_threads_pydoll(tab, threads_email, threads_password)
                print("✅ 登入完成")
            for term in batch_terms:
                urls = await search_and_collect_urls_pydoll(
                    tab, term,
                    cutoff_date=cutoff_date,
                    end_date=end_date,
                    max_scrolls=max_scrolls_per_search,
                )
                for item in urls:
                    u = item.get("url") or item
                    if u and u not in seen:
                        seen.add(u)
                        all_urls.append(item)
                await asyncio.sleep(random.uniform(3, 6))
        except Exception as e:
            print(f"❌ 瀏覽器執行出錯: {e}")
            raise
        finally:
            try:
                await browser.stop()
            except Exception:
                pass

        if batch_idx + 1 < len(batches):
            print(f"⏸️ 已完成 {len(batches[batch_idx])} 個搜尋，關閉瀏覽器並休息 {batch_rest_seconds} 秒避免 Rate Limit...")
            await asyncio.sleep(batch_rest_seconds)

    return all_urls


def collect_threads_urls_pydoll_sync(
    search_terms,
    cutoff_date=None,
    end_date=None,
    max_scrolls_per_search=50,
    threads_email=None,
    threads_password=None,
    user_data_dir=None,
    headless=False,
    batch_size=5,
    batch_rest_seconds=300,
):
    """collect_threads_urls_pydoll 的同步入口。每 batch_size 個搜尋後關閉瀏覽器休息 batch_rest_seconds 秒。"""
    if not PYDOLL_AVAILABLE:
        raise ImportError("請先安裝 pydoll-python: pip install pydoll-python")
    return asyncio.run(
        collect_threads_urls_pydoll(
            search_terms=search_terms,
            cutoff_date=cutoff_date,
            end_date=end_date,
            max_scrolls_per_search=max_scrolls_per_search,
            threads_email=threads_email,
            threads_password=threads_password,
            user_data_dir=user_data_dir,
            headless=headless,
            batch_size=batch_size,
            batch_rest_seconds=batch_rest_seconds,
        )
    )


def crawl_threads_pydoll(
    post_urls,
    output_path,
    name=None,
    last_crawled_time=None,
    end_crawled_time=None,
    threads_email=None,
    threads_password=None,
    max_concurrent=3,
    max_scrolls=5,
    max_comments_pages=70,
    delay_min=5.0,
    delay_max=10.0,
    user_data_dir=None,
    headless=False,
    batch_save_size=1,
):
    """
    使用 Pydoll 批次爬取 Threads 貼文（同步入口，內部執行 asyncio）。
    預設每抓完一篇即存檔（batch_save_size=1）。
    """
    if not PYDOLL_AVAILABLE:
        raise ImportError("請先安裝 pydoll-python: pip install pydoll-python")
    return asyncio.run(
        _crawl_batch_pydoll_async(
            post_urls=post_urls,
            output_path=output_path,
            name=name,
            last_crawled_time=last_crawled_time,
            end_crawled_time=end_crawled_time,
            threads_email=threads_email,
            threads_password=threads_password,
            max_concurrent=max_concurrent,
            max_scrolls=max_scrolls,
            max_comments_pages=max_comments_pages,
            delay_min=delay_min,
            delay_max=delay_max,
            user_data_dir=user_data_dir,
            headless=headless,
            batch_save_size=batch_save_size,
        )
    )
