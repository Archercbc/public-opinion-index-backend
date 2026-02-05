import json
import os

def convert_ptt_to_gemini(input_file, output_file):
    """
    將 PTT 爬蟲的扁平化 JSON 轉換為以用戶為中心、適用於 Ollama 分析的格式
    """
    if not os.path.exists(input_file):
        print(f"⚠️ Input file not found: {input_file}")
        return

    print(f"🔄 Converting {input_file} to Gemini format...")
    with open(input_file, 'r', encoding='utf-8') as f:
        raw_data = json.load(f)

    user_data = {}
    for item in raw_data:
        user_id = item.get('comment_user')
        if not user_id: continue
        
        if user_id not in user_data:
            user_data[user_id] = {"comments": []}
        
        # Try to use pre-parsed date/time if available (from new crawler), else parse from string
        date_str = item.get('date', '')
        time_str = item.get('time', '')
        raw_date = item.get('comment_date', item.get('post_date', ''))
        
        if not date_str or not time_str:
            # Fallback parsing if source doesn't have split fields
            import re
            d_match = re.search(r'(\d{1,2}/\d{1,2})', raw_date)
            t_match = re.search(r'(\d{1,2}:\d{1,2})', raw_date)
            if d_match: date_str = d_match.group(1)
            elif "/" in raw_date: date_str = raw_date.split(" ")[-2] if " " in raw_date else raw_date
            
            if t_match: time_str = t_match.group(1)
            elif ":" in raw_date: time_str = raw_date.split(" ")[-1] if " " in raw_date else ""

        user_data[user_id]["comments"].append({
            "標題": item.get('post_title', ''),
            "留言內容": item.get('comment_content', ''),
            "日期": raw_date, # Keep original full string for reference if needed, or replace with date_str? User asked to "split", usually implies adding fields.
            "date": date_str,
            "time": time_str,
            "來源": item.get('post_url', item.get('url', '')),
            "平台": "PTT"
        })

    os.makedirs(os.path.dirname(output_file), exist_ok=True)
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(user_data, f, ensure_ascii=False, indent=2)
    print(f"✅ Conversion complete. User count: {len(user_data)}")

if __name__ == "__main__":
    # Test path if needed
    pass
