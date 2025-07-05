#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import os
import glob

def check_data_count():
    """檢查URL數量和YouTube留言資料數量"""
    
    url_files = glob.glob('href/youtube_urls/*.json')
    youtube_data_files = glob.glob('youtube_data/*.json')
    
    print('=' * 60)
    print('URL文件統計:')
    print('=' * 60)
    total_urls = 0
    for file in sorted(url_files):
        name = os.path.basename(file).replace('video_urls_', '').replace('.json', '')
        try:
            with open(file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                url_count = len(data)
                total_urls += url_count
                print(f'{name:10s}: {url_count:4d} URLs')
        except Exception as e:
            print(f'{name:10s}: 讀取失敗 - {e}')
    
    print('=' * 60)
    print(f'總 URL 數量: {total_urls}')
    print('=' * 60)
    
    print('\nYouTube留言資料統計:')
    print('=' * 60)
    total_videos = 0
    total_comments = 0
    for file in sorted(youtube_data_files):
        name = os.path.basename(file).replace('youtube_', '').replace('.json', '')
        try:
            with open(file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                video_count = len(data)
                total_videos += video_count
                
                # 統計留言數
                comment_count = 0
                for video in data:
                    if '留言資料' in video:
                        comment_count += len(video['留言資料'])
                total_comments += comment_count
                
                print(f'{name:10s}: {video_count:4d} 影片, {comment_count:6d} 留言')
        except Exception as e:
            print(f'{name:10s}: 讀取失敗 - {e}')
    
    print('=' * 60)
    print(f'總影片數量: {total_videos}')
    print(f'總留言數量: {total_comments}')
    print('=' * 60)
    
    # 計算比例
    if total_urls > 0:
        video_ratio = (total_videos / total_urls) * 100
        print(f'影片抓取比例: {video_ratio:.2f}% ({total_videos}/{total_urls})')
    
    if total_videos > 0:
        avg_comments = total_comments / total_videos
        print(f'平均每影片留言數: {avg_comments:.2f}')

if __name__ == '__main__':
    check_data_count()
