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
        
        user_data[user_id]["comments"].append({
            "標題": item.get('post_title', ''),
            "留言內容": item.get('comment_content', ''),
            "日期": item.get('comment_date', item.get('post_date', '')),
            "來源": item.get('post_url', ''),
            "平台": "PTT",
            "讚數": 0 # Actually PTT doesn't have likes per comment easily in the flattened data unless scraped
        })

    os.makedirs(os.path.dirname(output_file), exist_ok=True)
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(user_data, f, ensure_ascii=False, indent=2)
    print(f"✅ Conversion complete. User count: {len(user_data)}")

if __name__ == "__main__":
    # Test path if needed
    pass
