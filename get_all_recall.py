from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from bs4 import BeautifulSoup
import json
import os
import time

page_url = "https://amaochen0110.github.io/Unseat/"

# 啟動瀏覽器 (這裡以 Chrome 為例)
driver = webdriver.Chrome()  # 確保 ChromeDriver 在您的 PATH 中

try:
    driver.get(page_url)

    # 等待彈出視窗的關閉按鈕出現 (最長等待 10 秒)
    wait = WebDriverWait(driver, 10)
    close_button = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, 'button.popup-close-btn')))

    # 點擊關閉按鈕
    # 點擊關閉按鈕
    close_button.click()
    time.sleep(1) # 等待按鈕點擊後的網頁變化

    # 增加額外的延遲，等待數據更新 (可以嘗試增加這個時間)
    time.sleep(3)

    # 現在可以使用 BeautifulSoup 解析點擊關閉按鈕後的網頁內容
    soup = BeautifulSoup(driver.page_source, 'html.parser')

    person_items = soup.find_all('div', class_='person-item')
    print(f"找到的 person-item 數量：{len(person_items)}")
    recall_data_list = []

    for item in person_items:
        data = {}

        # 抓取行政區和姓名
        name_group = item.find('div', class_='name-text-group')
        if name_group:
            area_span = name_group.find('span', class_='person-name-area')
            fullname_span = name_group.find('span', class_='person-name-fullname')
            data['行政區'] = area_span.text if area_span else None
            data['姓名'] = fullname_span.text if fullname_span else None

        # 抓取社群連結
        icon_container = item.find('div', class_='icon-container')
        if icon_container:
            links = {}
            for a_tag in icon_container.find_all('a', class_='icon-link', href=True):
                img_tag = a_tag.find('img', alt=True)
                if img_tag and a_tag['href']:
                    links[img_tag['alt']] = a_tag['href']
            data['社群連結'] = links

        # 抓取目標資訊
        goal_info = item.find('div', class_='goal-info')
        if goal_info:
            count_span = goal_info.find('span', class_='count-info')
            min_threshold_span = goal_info.find('span', class_='min-threshold')
            min_target_span = goal_info.find('span', class_='min-target')
            data['目前收件'] = count_span.text.replace('目前收件：', '').strip() if count_span else None
            data['罷免門檻'] = min_threshold_span.text.replace('門檻：', '').strip() if min_threshold_span else None
            data['罷免目標'] = min_target_span.text.replace('目標：', '').strip() if min_target_span else None

        # 抓取進度資訊
        progress_block = item.find('div', class_='progress-block')
        if progress_block:
            progress_percent_div = progress_block.find('div', class_='day-info')
            if progress_percent_div and '進度：' in progress_percent_div.text:
                data['進度'] = progress_percent_div.text.replace('進度：', '').strip()
            day_info_div = progress_block.find_all('div', class_='day-info')
            print(day_info_div)
            if len(day_info_div) >= 2:
                days_text = day_info_div[1].text.split('/')[0].replace('第', '').replace('天', '').strip()
                total_days_text = day_info_div[1].text.split('/')[1].replace('天', '').strip()
                status_tag = day_info_div[1].find('div')
                data['已進行天數'] = days_text
                data['總天數'] = total_days_text
                data['狀態'] = status_tag.text.strip() if status_tag else "未達法定門檻"
        recall_data_list.append(data)

    # 只印出每個立委的特定資訊
    for record in recall_data_list:
        print(f"行政區：{record.get('行政區', 'N/A')}")
        print(f"姓名：{record.get('姓名', 'N/A')}")
        print(f"目前收件：{record.get('目前收件', 'N/A')}")
        print(f"進度：{record.get('進度', 'N/A')}")
        print(f"已進行天數：{record.get('已進行天數', 'N/A')}")
        print(f"總天數：{record.get('總天數', 'N/A')}")
        print(f"狀態：{record.get('狀態', 'N/A')}")
        print("-" * 20)

    # 保存到 .json 檔案
    output_dir = './data'
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)
    output_filename = os.path.join(output_dir, 'recall_data_selenium.json')
    with open(output_filename, 'w', encoding='utf-8') as f:
        json.dump(recall_data_list, f, ensure_ascii=False, indent=4)
    print(f"罷免案資料已保存到 {output_filename}")

except Exception as e:
    print(f"發生錯誤：{e}")

# 將 driver.quit() 移到 try 區塊的最後，只有在程式碼正常執行完畢後才關閉
# 如果發生異常，則不會執行到這行，瀏覽器視窗會保持開啟
# finally:
#     driver.quit()

# 讓程式碼在正常執行完畢後暫停，以便您查看瀏覽器
input("程式執行完畢，請按 Enter 鍵關閉瀏覽器...")
driver.quit()