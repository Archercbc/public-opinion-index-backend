from backend.asseccerios import *

target = '羅智強'

print("--- 測試單一立委資料獲取 ---")
data = get_legislator_data(target)
print(f"{target}: {len(data)} 筆資料, 前兩筆: {data[:2]}")

print("\n--- 測試立委基本資料獲取 ---")
info = get_legislator_by_name(target)
print(f"{target}基本資料: {info}")

print("\n--- 測試立委情感統計獲取 ---")
stats = get_legislator_sentiment_stats(target)
print(f"{target}情感統計: {stats}")

print("\n--- 測試更新立委分析數據 ---")
update_legislator_analysis(target, {"支持罷免人數": 10, "反對罷免人數": 5}, {"快樂": 2, "生氣": 1})
print("已更新分析數據。")
updated_stats = get_legislator_sentiment_stats(target)
print(f"更新後{target}情感統計: {updated_stats}")