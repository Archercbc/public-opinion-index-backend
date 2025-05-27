import os
import json
import re
from datetime import datetime, timedelta

# 來源資料夾
PTT_DIR = './pttdata'
THREADS_DIR = './threads'
YOUTUBE_DIR = './youtube_data'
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

def main():
    ptt_names = get_names_from_dir(PTT_DIR, 'ptt_')
    threads_names = get_names_from_dir(THREADS_DIR, 'threads_')
    youtube_names = get_names_from_dir(YOUTUBE_DIR, 'youtube_')
    all_names = ptt_names | threads_names | youtube_names
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    for name in all_names:
        merged = []
        ptt_file = os.path.join(PTT_DIR, f'ptt_{name}.json')
        if os.path.exists(ptt_file):
            merged.extend(parse_ptt(ptt_file))
        threads_file = os.path.join(THREADS_DIR, f'threads_{name}.json')
        if os.path.exists(threads_file):
            merged.extend(parse_threads(threads_file))
        youtube_file = os.path.join(YOUTUBE_DIR, f'youtube_{name}.json')
        if os.path.exists(youtube_file):
            merged.extend(parse_youtube(youtube_file))
        if merged:
            with open(os.path.join(OUTPUT_DIR, f'{name}.json'), 'w', encoding='utf-8') as f:
                json.dump(merged, f, ensure_ascii=False, indent=2)
    print('合併完成！')

if __name__ == '__main__':
    main() 