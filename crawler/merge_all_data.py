import os
import json
import re
import argparse
from datetime import datetime, timedelta

# 來源資料夾
PTT_DIR = './pttdata'
THREADS_DIR = './threads'
YOUTUBE_DIR = './youtube_data'
FB_DIR = './facebook_data'
OUTPUT_DIR = './alldata'

# 日期正則
RE_DAYS_AGO = re.compile(r'(\d+)天前')
RE_WEEKS_AGO = re.compile(r'(\d+)(?:周|週|星期)前')
RE_MONTHS_AGO = re.compile(r'(\d+)月前')
RE_YEARS_AGO = re.compile(r'(\d+)年[前]?')
RE_X_AGO = [RE_DAYS_AGO, RE_WEEKS_AGO, RE_MONTHS_AGO, RE_YEARS_AGO]

# 取得所有人物名稱（不含前綴）
def get_names_from_dir(directory, prefix):
    names = set()
    for fname in os.listdir(directory):
        if fname.endswith('.json') and fname.startswith(prefix):
            name = fname[len(prefix):-5]
            names.add(name)
    return names

def parse_relative_date(text, today=None):
    if today is None:
        today = datetime.today()
    if not text:
        return ''
    text = str(text)
    for regex in RE_X_AGO:
        m = regex.search(text)
        if m and m.group(1):
            num = int(m.group(1))
            if regex is RE_DAYS_AGO:
                return (today - timedelta(days=num)).strftime('%Y-%m-%d')
            elif regex is RE_WEEKS_AGO:
                return (today - timedelta(weeks=num)).strftime('%Y-%m-%d')
            elif regex is RE_MONTHS_AGO:
                return (today - timedelta(days=num*30)).strftime('%Y-%m-%d')
            elif regex is RE_YEARS_AGO:
                return (today.replace(year=today.year-num)).strftime('%Y-%m-%d')
    # 若為 YYYY/MM/DD 或 YYYY-MM-DD
    try:
        dt = datetime.strptime(text, '%Y/%m/%d')
        return dt.strftime('%Y-%m-%d')
    except:
        pass
    try:
        dt = datetime.strptime(text, '%Y-%m-%d')
        return dt.strftime('%Y-%m-%d')
    except:
        pass
    if '小時前' in text or '分鐘前' in text or '秒前' in text:
        return today.strftime('%Y-%m-%d')
    return text  # fallback

def parse_ptt(file_path):
    with open(file_path, encoding='utf-8') as f:
        data = json.load(f)
    result = []
    for item in data:
        # 主留言
        result.append({
            '標題': item.get('標題', ''),
            '留言內容': item.get('留言', ''),
            '情感標籤': '',
            '情緒': '',
            '日期': parse_relative_date(item.get('日期', '')),
            '用戶': item.get('用戶', ''),
            '上文留言': '',
            'source': 'ptt'
        })
        # 回覆
        for reply in item.get('回覆', []):
            result.append({
                '標題': item.get('標題', ''),
                '留言內容': reply.get('留言', ''),
                '情感標籤': '',
                '情緒': '',
                '日期': parse_relative_date(reply.get('日期', '')),
                '用戶': reply.get('用戶', ''),
                '上文留言': item.get('留言', ''),
                'source': 'ptt'
            })
    return result

def parse_youtube(file_path):
    with open(file_path, encoding='utf-8') as f:
        data = json.load(f)
    result = []
    for video in data:
        title = video.get('影片標題', '')
        for comment in video.get('留言資料', []):
            main = comment.get('主留言', {})
            result.append({
                '標題': title,
                '留言內容': main.get('留言內容', ''),
                '情感標籤': '',
                '情緒': '',
                '日期': parse_relative_date(main.get('留言時間', '')),
                '用戶': main.get('用戶名', ''),
                '上文留言': '',
                'source': 'yt'
            })
            for reply in comment.get('回覆', []):
                result.append({
                    '標題': title,
                    '留言內容': reply.get('回覆留言內容', ''),
                    '情感標籤': '',
                    '情緒': '',
                    '日期': parse_relative_date(reply.get('回覆留言時間', '')),
                    '用戶': reply.get('回覆留言者', ''),
                    '上文留言': main.get('留言內容', ''),
                    'source': 'yt'
                })
    return result

def parse_threads(file_path):
    with open(file_path, encoding='utf-8') as f:
        data = json.load(f)
    result = []
    for item in data:
        # 核心改動：檢查 item 是否為字典類型
        if isinstance(item, dict):
            post = item.get('主貼文', {})
            title = post.get('內容', '')
            for reply in item.get('回覆', []):
                result.append({
                    '標題': title,
                    '留言內容': reply.get('留言', ''),
                    '情感標籤': '',
                    '情緒': '',
                    '日期': parse_relative_date(reply.get('時間', '')),
                    '用戶': reply.get('用戶', ''),
                    '上文留言': '',
                    'source': 'threads'
                })
        else:
            print(f"警告: 檔案 '{file_path}' 中發現非字典型態的 Threads 項目，已跳過: {item}")
    return result

def parse_facebook(file_path):
    """解析 Facebook 資料檔案"""
    with open(file_path, encoding='utf-8') as f:
        data = json.load(f)
    result = []
    for item in data:
        if isinstance(item, dict):
            result.append({
                '標題': item.get('標題', ''),
                '留言內容': item.get('留言內容', ''),
                '情感標籤': '',
                '情緒': '',
                '日期': parse_relative_date(item.get('日期', '')),
                '用戶': item.get('用戶', ''),
                '上文留言': '',
                'source': 'fb'
            })
    return result

def main():
    # 設定命令列參數
    parser = argparse.ArgumentParser(description='合併社群媒體資料')
    parser.add_argument('--source', choices=['all', 'ptt', 'youtube', 'threads', 'fb'], 
                        default='all', help='要合併的資料來源 (預設: all)')
    args = parser.parse_args()
    
    # 獲取所有名稱
    ptt_names = get_names_from_dir(PTT_DIR, 'ptt_')
    threads_names = get_names_from_dir(THREADS_DIR, 'threads_')
    youtube_names = get_names_from_dir(YOUTUBE_DIR, 'youtube_')
    
    # 根據選擇的來源篩選名稱
    if args.source == 'all':
        all_names = ptt_names | threads_names | youtube_names
        sources_to_process = ['ptt', 'threads', 'youtube', 'fb']
    elif args.source == 'ptt':
        all_names = ptt_names
        sources_to_process = ['ptt']
    elif args.source == 'youtube':
        all_names = youtube_names
        sources_to_process = ['youtube']
    elif args.source == 'threads':
        all_names = threads_names
        sources_to_process = ['threads']
    elif args.source == 'fb':
        # 對於 Facebook，可能需要特殊處理，這裡只是示例
        all_names = ptt_names  # 使用相同的名稱
        sources_to_process = ['fb']
    
    print(f"開始合併 {args.source} 資料...")
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    for name in all_names:
        merged = []
        
        # 處理 PTT 資料
        if 'ptt' in sources_to_process:
            ptt_file = os.path.join(PTT_DIR, f'ptt_{name}.json')
            if os.path.exists(ptt_file):
                ptt_data = parse_ptt(ptt_file)
                merged.extend(ptt_data)
                print(f"已合併 {name} 的 PTT 資料 ({len(ptt_data)} 筆)")
        
        # 處理 Threads 資料
        if 'threads' in sources_to_process:
            threads_file = os.path.join(THREADS_DIR, f'threads_{name}.json')
            if os.path.exists(threads_file):
                threads_data = parse_threads(threads_file)
                merged.extend(threads_data)
                print(f"已合併 {name} 的 Threads 資料 ({len(threads_data)} 筆)")
        
        # 處理 YouTube 資料
        if 'youtube' in sources_to_process:
            youtube_file = os.path.join(YOUTUBE_DIR, f'youtube_{name}.json')
            if os.path.exists(youtube_file):
                youtube_data = parse_youtube(youtube_file)
                merged.extend(youtube_data)
                print(f"已合併 {name} 的 YouTube 資料 ({len(youtube_data)} 筆)")
        
        # 處理 Facebook 資料
        if 'fb' in sources_to_process:
            # 檢查 FB_DIR 目錄
            fb_file = os.path.join(FB_DIR, f'fb_{name}.json')
            if os.path.exists(fb_file):
                fb_data = parse_facebook(fb_file)
                merged.extend(fb_data)
                print(f"已合併 {name} 的 Facebook 資料 ({len(fb_data)} 筆)")
            else:
                # 嘗試在 PTT_DIR 中尋找 Facebook 資料（兼容舊版路徑）
                fb_file = os.path.join(PTT_DIR, f'fb_{name}.json')
                if os.path.exists(fb_file):
                    fb_data = parse_facebook(fb_file)
                    merged.extend(fb_data)
                    print(f"已合併 {name} 的 Facebook 資料 (從舊路徑, {len(fb_data)} 筆)")
        
        # 寫入合併後的資料
        if merged:
            output_file = os.path.join(OUTPUT_DIR, f'{name}.json')
            with open(output_file, 'w', encoding='utf-8') as f:
                json.dump(merged, f, ensure_ascii=False, indent=2)
            print(f"已將 {name} 的合併資料 ({len(merged)} 筆) 寫入 {output_file}")
    
    print('合併完成！')

if __name__ == '__main__':
    main()