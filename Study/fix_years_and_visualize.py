import json
import os
from datetime import datetime
import sys

# Add current dir to path to allow importing visualize_stats if needed
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
try:
    import visualize_stats
except ImportError:
    pass

def fix_years(target_name):
    base_dir = os.path.dirname(os.path.abspath(__file__))
    
    # 1. Load Href Data (Source of correct dates)
    href_path = os.path.join(base_dir, "href", "ptt", f"{target_name}.json")
    if not os.path.exists(href_path):
        print(f"❌ Href file not found: {href_path}")
        return

    with open(href_path, 'r', encoding='utf-8') as f:
        href_data = json.load(f)
    
    # Map URL -> Year (int)
    url_year_map = {}
    for item in href_data:
        url = item.get("url")
        post_time = item.get("post_time") # "2025-12-31"
        if url and post_time:
            try:
                year = int(post_time.split("-")[0])
                url_year_map[url] = year
            except: pass
            
    print(f"🔗 Loaded {len(url_year_map)} URL dates.")

    # 2. Load Final Data
    final_data_path = os.path.join(base_dir, "processed", "final_data", f"{target_name}_使用者分析.json")
    if not os.path.exists(final_data_path):
        print(f"❌ Final data not found: {final_data_path}")
        return

    with open(final_data_path, 'r', encoding='utf-8') as f:
        final_data = json.load(f)

    # 3. Update Years
    updated_count = 0
    for user_record in final_data:
        raw_data = user_record.get("原始資料") or user_record.get("original_data") or {}
        comments = raw_data.get("comments", [])
        
        for c in comments:
            url = c.get("來源") or c.get("url")
            date_str = c.get("date", "") # "02/04"
            if url in url_year_map and date_str:
                correct_year = url_year_map[url]
                # Update date string to include year? 
                # Or just add a "year" field?
                # visualize_stats parses "date" and "time".
                # It combines them with current year.
                # Let's verify visualize_stats logic.
                # It does: `dt_str = f"{current_year}/{date_str} {time_str}"`
                # So we should probably inject the year into date_str or let visualize_stats handle a full date.
                
                # Modifying date_str to "YYYY/MM/DD"
                # Existing "02/04" -> "2025/02/04"
                
                # Check if already has year
                if len(date_str.split("/")) == 2:
                    new_date_str = f"{correct_year}/{date_str}"
                    c["date"] = new_date_str
                    updated_count += 1
            
    # 4. Save
    with open(final_data_path, 'w', encoding='utf-8') as f:
        json.dump(final_data, f, ensure_ascii=False, indent=2)
    
    print(f"✅ Updated {updated_count} comments with correct years.")
    
    # 5. Visualize
    print("🔄 Regenerating visualizations...")
    import visualize_stats
    # We need to patch visualize_stats to handle "YYYY/MM/DD" if it doesn't already
    # But let's check visualize_stats code...
    # It does: `dt_str = f"{current_year}/{date_str} {time_str}"`
    # If date_str is "2025/02/04", format becomes "2026/2025/02/04 12:00", which breaks strptime "%Y/%m/%d %H:%M"
    
    # Wait, I need to update visualize_stats.py FIRST to support year in string.
    
if __name__ == "__main__":
    target = "0050"
    fix_years(target)
