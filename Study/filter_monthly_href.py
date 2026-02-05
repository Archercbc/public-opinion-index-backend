import json
import os
from datetime import datetime

target_file = r"c:\Users\User\Desktop\github\Legislative-recall-backend\Study\href\ptt\0050.json"

if not os.path.exists(target_file):
    print(f"File not found: {target_file}")
    exit(1)

with open(target_file, 'r', encoding='utf-8') as f:
    data = json.load(f)

print(f"Original count: {len(data)}")

# Filter to one per month
# Key: "YYYY-MM", Value: item
monthly_data = {}

# Sort data by date first to ensure consistency (optional, but good)
# Assuming date format is YYYY-MM-DD
data.sort(key=lambda x: x.get('post_time', ''), reverse=True)

for item in data:
    post_time = item.get('post_time')
    if not post_time:
        continue
    
    try:
        # Extract YYYY-MM
        dt = datetime.strptime(post_time, "%Y-%m-%d")
        key = dt.strftime("%Y-%m")
        
        # Only keep the first one encountered (which is the latest due to sort reverse=True)
        if key not in monthly_data:
            monthly_data[key] = item
    except Exception as e:
        print(f"Skipping invalid date: {post_time} ({e})")
        continue

filtered_list = list(monthly_data.values())
filtered_list.sort(key=lambda x: x['post_time'], reverse=True)

print(f"Filtered count: {len(filtered_list)}")
print("Months kept:", sorted(monthly_data.keys(), reverse=True))

# Backup original
backup_file = target_file + ".bak"
with open(backup_file, 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
print(f"Original backed up to {backup_file}")

# Save filtered
with open(target_file, 'w', encoding='utf-8') as f:
    json.dump(filtered_list, f, ensure_ascii=False, indent=2)
print(f"Filtered data saved to {target_file}")
