#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
爬取全台大罷免網站，提取立委的 Threads 和 YouTube 連結

網站：https://amaochen0110.github.io/Unseat/
"""

import requests
import json
import logging
from typing import List, Dict, Optional
from pathlib import Path
import re

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

try:
    from bs4 import BeautifulSoup
    BS4_AVAILABLE = True
except ImportError:
    BS4_AVAILABLE = False
    logger.warning("⚠️ beautifulsoup4 未安裝，將使用正則表達式解析 HTML")

try:
    from bs4 import BeautifulSoup
    BS4_AVAILABLE = True
except ImportError:
    BS4_AVAILABLE = False
    logger.warning("⚠️ beautifulsoup4 未安裝，將使用正則表達式解析 HTML")

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def extract_social_links(icon_container) -> Dict[str, Optional[str]]:
    """
    從 icon-container 中提取社交媒體連結
    
    參數：
    - icon_container: BeautifulSoup 元素
    
    返回：
    - 包含各種社交媒體連結的字典
    """
    links = {
        "threads": None,
        "youtube": None,
        "facebook": None,
        "instagram": None,
        "line": None,
        "twitter": None,
        "official": None
    }
    
    if not icon_container:
        return links
    
    # 查找所有連結
    for link in icon_container.find_all('a', class_='icon-link'):
        href = link.get('href', '')
        if not href:
            continue
        
        # 判斷連結類型
        if 'threads' in href.lower() or 'threads.net' in href:
            links['threads'] = href
        elif 'youtube' in href.lower() or 'youtu.be' in href:
            links['youtube'] = href
        elif 'facebook' in href.lower() or 'fb.com' in href:
            links['facebook'] = href
        elif 'instagram' in href.lower():
            links['instagram'] = href
        elif 'line.me' in href.lower():
            links['line'] = href
        elif 'twitter.com' in href.lower() or 'x.com' in href.lower():
            links['twitter'] = href
        elif 'linktr.ee' in href.lower() or 'link' in link.get('class', []):
            links['official'] = href
    
    return links


def extract_number(text: str) -> Optional[int]:
    """
    從文字中提取數字（移除 + 號和逗號）
    
    參數：
    - text: 包含數字的文字
    
    返回：
    - 提取的數字，如果無法提取則返回 None
    """
    if not text:
        return None
    
    # 移除 + 號和逗號，只保留數字
    numbers = re.findall(r'\d+', text.replace(',', '').replace('+', ''))
    if numbers:
        try:
            return int(''.join(numbers))
        except ValueError:
            return None
    return None


def crawl_with_regex(html_text: str) -> List[Dict]:
    """
    使用正則表達式解析 HTML（當 BeautifulSoup 不可用時）
    
    參數：
    - html_text: HTML 文字
    
    返回：
    - 立委資訊列表
    """
    results = []
    
    # 使用正則表達式查找所有立委名稱（更寬鬆的模式）
    name_pattern = r'person-name-fullname[^>]*>([^<]+)</span>'
    area_pattern = r'person-name-area[^>]*>([^<]+)</span>'
    
    # 查找所有立委名稱
    names = re.findall(name_pattern, html_text)
    areas = re.findall(area_pattern, html_text)
    
    logger.info(f"📊 找到 {len(names)} 個立委名稱，{len(areas)} 個地區")
    
    if not names:
        logger.warning("⚠️ 無法找到立委名稱，可能是動態載入內容，需要 Selenium")
        return []
    
    # 為每個名稱查找對應的區塊和連結
    for i, name in enumerate(names):
        area = areas[i] if i < len(areas) else ""
        name = name.strip()
        area = area.strip()
        
        # 查找該名稱附近的 HTML 區塊（前後各 10000 字元）
        name_escaped = re.escape(name)
        name_pos = html_text.find(f'person-name-fullname')
        if name_pos == -1:
            # 嘗試更寬鬆的搜尋
            name_pos = html_text.find(name)
        
        if name_pos == -1:
            continue
        
        block_start = max(0, name_pos - 5000)
        block_end = min(len(html_text), name_pos + 10000)
        block = html_text[block_start:block_end]
        
        # 提取連結（在該區塊中查找）
        threads_match = re.search(r'href="([^"]*(?:threads|threads\.net)[^"]*)"', block, re.IGNORECASE)
        youtube_match = re.search(r'href="([^"]*(?:youtube|youtu\.be)[^"]*)"', block, re.IGNORECASE)
        facebook_match = re.search(r'href="([^"]*facebook[^"]*)"', block, re.IGNORECASE)
        instagram_match = re.search(r'href="([^"]*instagram[^"]*)"', block, re.IGNORECASE)
        line_match = re.search(r'href="([^"]*line\.me[^"]*)"', block, re.IGNORECASE)
        twitter_match = re.search(r'href="([^"]*(?:twitter|x\.com)[^"]*)"', block, re.IGNORECASE)
        official_match = re.search(r'href="([^"]*linktr\.ee[^"]*)"', block, re.IGNORECASE)
        
        result = {
            "地區": area,
            "立委名稱": name,
            "threads": threads_match.group(1) if threads_match else None,
            "youtube": youtube_match.group(1) if youtube_match else None,
            "facebook": facebook_match.group(1) if facebook_match else None,
            "instagram": instagram_match.group(1) if instagram_match else None,
            "line": line_match.group(1) if line_match else None,
            "twitter": twitter_match.group(1) if twitter_match else None,
            "official": official_match.group(1) if official_match else None,
            "目前收件": None,
            "門檻": None,
            "目標": None,
            "進度百分比": None
        }
        
        results.append(result)
        logger.debug(f"✅ 提取: {area} {name} - Threads: {result['threads']}, YouTube: {result['youtube']}")
    
    return results


def crawl_unseat_website(url: str = "https://amaochen0110.github.io/Unseat/") -> List[Dict]:
    """
    爬取全台大罷免網站
    
    參數：
    - url: 網站 URL
    
    返回：
    - 立委資訊列表
    """
    try:
        logger.info(f"🔍 開始爬取網站: {url}")
        
        # 發送請求
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()
        
        # 如果 BeautifulSoup 不可用，使用正則表達式
        if not BS4_AVAILABLE:
            logger.warning("⚠️ BeautifulSoup 不可用，使用正則表達式解析...")
            return crawl_with_regex(response.text)
        
        # 解析 HTML
        html_text = response.text
        soup = BeautifulSoup(html_text, 'html.parser')
        
        # 查找所有立委項目（嘗試多種選擇器）
        person_items = soup.find_all('div', class_='person-item')
        if not person_items:
            # 嘗試查找包含 person-item 的所有 div
            person_items = soup.find_all('div', {'class': re.compile(r'person-item')})
        if not person_items:
            # 嘗試查找包含 person-name-fullname 的所有元素
            name_elements = soup.find_all('span', class_='person-name-fullname')
            if name_elements:
                logger.info(f"📊 找到 {len(name_elements)} 個立委名稱，嘗試從父元素提取...")
                # 從名稱元素的父元素開始查找
                person_items = []
                for name_elem in name_elements:
                    # 向上查找 person-item
                    parent = name_elem.parent
                    while parent and parent.name != 'body':
                        if 'person-item' in parent.get('class', []):
                            person_items.append(parent)
                            break
                        parent = parent.parent
        
        # 如果還是找不到，可能是動態載入，嘗試使用 Selenium
        if not person_items:
            logger.warning("⚠️ 使用 requests 無法找到內容，可能是動態載入，嘗試使用 Selenium...")
            try:
                from selenium import webdriver
                from selenium.webdriver.common.by import By
                from selenium.webdriver.support.ui import WebDriverWait
                from selenium.webdriver.support import expected_conditions as EC
                from selenium.webdriver.chrome.options import Options
                import time
                
                # 使用 Selenium 處理動態內容
                chrome_options = Options()
                chrome_options.add_argument('--headless')
                chrome_options.add_argument('--no-sandbox')
                chrome_options.add_argument('--disable-dev-shm-usage')
                chrome_options.add_argument('--disable-gpu')
                driver = webdriver.Chrome(options=chrome_options)
                
                try:
                    driver.get(url)
                    # 等待內容載入
                    time.sleep(5)
                    # 等待 person-item 出現（最多等待 10 秒）
                    try:
                        WebDriverWait(driver, 10).until(
                            EC.presence_of_element_located((By.CLASS_NAME, "person-item"))
                        )
                    except:
                        logger.warning("⚠️ 等待 person-item 超時，但繼續解析...")
                    
                    # 再等待一下確保內容完全載入
                    time.sleep(3)
                    html_text = driver.page_source
                    driver.quit()
                    
                    # 重新解析
                    soup = BeautifulSoup(html_text, 'html.parser')
                    person_items = soup.find_all('div', class_='person-item')
                    logger.info(f"📊 使用 Selenium 後找到 {len(person_items)} 個立委項目")
                except Exception as e:
                    logger.error(f"❌ Selenium 處理失敗: {e}")
                    if driver:
                        driver.quit()
                    # 如果 Selenium 失敗，嘗試使用正則表達式
                    return crawl_with_regex(html_text)
            except ImportError:
                logger.warning("⚠️ Selenium 未安裝，使用正則表達式解析...")
                return crawl_with_regex(html_text)
        
        logger.info(f"📊 找到 {len(person_items)} 個立委項目")
        
        results = []
        
        for item in person_items:
            try:
                # 提取立委名稱和地區
                name_group = item.find('div', class_='name-text-group')
                if not name_group:
                    continue
                
                area_span = name_group.find('span', class_='person-name-area')
                name_span = name_group.find('span', class_='person-name-fullname')
                
                area = area_span.get_text(strip=True) if area_span else ""
                name = name_span.get_text(strip=True) if name_span else ""
                
                if not name:
                    continue
                
                # 提取社交媒體連結
                icon_container = item.find('div', class_='icon-container')
                social_links = extract_social_links(icon_container)
                
                # 提取連署進度資訊
                goal_info = item.find('div', class_='goal-info')
                current_count = None
                threshold = None
                target = None
                
                if goal_info:
                    count_info = goal_info.find('span', class_='count-info')
                    threshold_span = goal_info.find('span', class_='min-threshold')
                    target_span = goal_info.find('span', class_='min-target')
                    
                    if count_info:
                        current_count = extract_number(count_info.get_text(strip=True))
                    if threshold_span:
                        threshold = extract_number(threshold_span.get_text(strip=True))
                    if target_span:
                        target = extract_number(target_span.get_text(strip=True))
                
                # 提取進度百分比
                progress_info = item.find('div', class_='info-container')
                progress_percent = None
                if progress_info:
                    day_info = progress_info.find('div', class_='day-info')
                    if day_info:
                        progress_text = day_info.get_text(strip=True)
                        # 提取百分比（例如：進度：109.8%）
                        progress_match = re.search(r'進度[：:]\s*([\d.]+)%', progress_text)
                        if progress_match:
                            try:
                                progress_percent = float(progress_match.group(1))
                            except ValueError:
                                pass
                
                # 建立結果字典
                result = {
                    "地區": area,
                    "立委名稱": name,
                    "threads": social_links['threads'],
                    "youtube": social_links['youtube'],
                    "facebook": social_links['facebook'],
                    "instagram": social_links['instagram'],
                    "line": social_links['line'],
                    "twitter": social_links['twitter'],
                    "official": social_links['official'],
                    "目前收件": current_count,
                    "門檻": threshold,
                    "目標": target,
                    "進度百分比": progress_percent
                }
                
                results.append(result)
                logger.debug(f"✅ 提取: {area} {name} - Threads: {social_links['threads']}, YouTube: {social_links['youtube']}")
                
            except Exception as e:
                logger.error(f"❌ 處理立委項目時發生錯誤: {e}")
                continue
        
        logger.info(f"✅ 成功提取 {len(results)} 位立委的資訊")
        return results
        
    except Exception as e:
        logger.error(f"❌ 爬取網站失敗: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return []


def save_results(results: List[Dict], output_path: str = "unseat_data.json"):
    """
    儲存結果到 JSON 檔案
    
    參數：
    - results: 立委資訊列表
    - output_path: 輸出檔案路徑
    """
    try:
        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        
        logger.info(f"💾 結果已儲存至: {output_file}")
        
    except Exception as e:
        logger.error(f"❌ 儲存結果失敗: {e}")


def save_to_csv(results: List[Dict], output_path: str = "unseat_data.csv"):
    """
    儲存結果到 CSV 檔案
    
    參數：
    - results: 立委資訊列表
    - output_path: 輸出檔案路徑
    """
    try:
        import csv
        
        if not results:
            logger.warning("⚠️ 沒有資料可儲存")
            return
        
        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)
        
        # 取得所有欄位
        fieldnames = list(results[0].keys())
        
        with open(output_file, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(results)
        
        logger.info(f"💾 CSV 結果已儲存至: {output_file}")
        
    except Exception as e:
        logger.error(f"❌ 儲存 CSV 失敗: {e}")


def main():
    """主函數"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="爬取全台大罷免網站，提取立委的 Threads 和 YouTube 連結"
    )
    parser.add_argument(
        "--url",
        type=str,
        default="https://amaochen0110.github.io/Unseat/",
        help="網站 URL（預設: https://amaochen0110.github.io/Unseat/）"
    )
    parser.add_argument(
        "--output",
        type=str,
        default="unseat_data.json",
        help="輸出 JSON 檔案路徑（預設: unseat_data.json）"
    )
    parser.add_argument(
        "--csv",
        type=str,
        help="輸出 CSV 檔案路徑（可選）"
    )
    
    args = parser.parse_args()
    
    # 爬取網站
    results = crawl_unseat_website(args.url)
    
    if not results:
        logger.error("❌ 沒有提取到任何資料")
        return 1
    
    # 儲存結果
    save_results(results, args.output)
    
    if args.csv:
        save_to_csv(results, args.csv)
    
    # 顯示統計
    logger.info("")
    logger.info("=" * 60)
    logger.info("📊 統計資訊")
    logger.info("=" * 60)
    logger.info(f"總立委數: {len(results)}")
    
    threads_count = sum(1 for r in results if r.get('threads'))
    youtube_count = sum(1 for r in results if r.get('youtube'))
    
    logger.info(f"有 Threads 連結: {threads_count} 位")
    logger.info(f"有 YouTube 連結: {youtube_count} 位")
    logger.info("")
    
    # 顯示前 5 位立委的資訊
    logger.info("前 5 位立委資訊：")
    for i, result in enumerate(results[:5], 1):
        logger.info(f"{i}. {result['地區']} {result['立委名稱']}")
        logger.info(f"   Threads: {result.get('threads', '無')}")
        logger.info(f"   YouTube: {result.get('youtube', '無')}")
    
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())

