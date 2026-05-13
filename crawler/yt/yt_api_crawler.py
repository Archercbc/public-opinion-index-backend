#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube API 爬蟲

使用 YouTube Data API v3 抓取影片評論
儲存格式與 yt_crawler.py 一致

使用方式：
  python backend/crawler/yt/yt_api_crawler.py --name 呂玉玲 --target-type legislator
  python backend/crawler/yt/yt_api_crawler.py --video-ids hbTsNpCg5N4 R5T2gR6L-n8 --name 測試
"""

import os
import json
import argparse
import logging
from datetime import datetime
from typing import List, Dict, Any, Optional

try:
    import googleapiclient.discovery
    GOOGLE_API_AVAILABLE = True
except ImportError:
    GOOGLE_API_AVAILABLE = False
    logging.warning("googleapiclient 未安裝，無法使用 YouTube API")

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)


def get_video_info(youtube, video_id: str) -> Dict[str, str]:
    """獲取影片資訊（標題、頻道名稱等）"""
    try:
        request = youtube.videos().list(
            part="snippet",
            id=video_id
        )
        response = request.execute()
        
        if response.get("items"):
            snippet = response["items"][0]["snippet"]
            return {
                "title": snippet.get("title", "未知標題"),
                "channelTitle": snippet.get("channelTitle", "未知頻道"),
                "publishedAt": snippet.get("publishedAt", ""),
            }
    except Exception as e:
        logger.warning(f"獲取影片資訊失敗 {video_id}: {e}")
    
    return {
        "title": "未知標題",
        "channelTitle": "未知頻道",
        "publishedAt": "",
    }


def get_comments(youtube, video_id: str, max_results: int = 100) -> List[Dict[str, Any]]:
    """
    獲取影片的所有評論（包含回覆）
    
    參數：
    - youtube: YouTube API 服務物件
    - video_id: 影片 ID
    - max_results: 每次請求的最大結果數（最多 100）
    
    返回：
    - 評論列表，格式與 yt_crawler.py 一致
    """
    all_comments = []
    next_page_token = None
    
    while True:
        try:
            request = youtube.commentThreads().list(
                part="snippet,replies",
                videoId=video_id,
                maxResults=min(max_results, 100),  # API 限制最多 100
                pageToken=next_page_token,
                order="time",  # 最新優先
                textFormat="plainText"
            )
            response = request.execute()
            
            for item in response.get("items", []):
                # 主留言
                top_level = item["snippet"]["topLevelComment"]["snippet"]
                main_comment = {
                    "用戶名": top_level.get("authorDisplayName", "未知用戶"),
                    "留言內容": top_level.get("textDisplay", ""),
                    "留言時間": top_level.get("publishedAt", ""),
                    "按讚數": top_level.get("likeCount", 0),
                }
                
                # 回覆
                replies = []
                if "replies" in item:
                    for reply_item in item["replies"]["comments"]:
                        reply_snippet = reply_item["snippet"]
                        replies.append({
                            "回覆留言用戶": reply_snippet.get("authorDisplayName", "未知用戶"),
                            "回覆留言內容": reply_snippet.get("textDisplay", ""),
                            "回覆留言時間": reply_snippet.get("publishedAt", ""),
                            "按讚數": reply_snippet.get("likeCount", 0),
                        })
                
                # 建立與 yt_crawler.py 一致的格式
                comment_data = {
                    "主留言": main_comment,
                    "回覆": replies,
                }
                
                all_comments.append(comment_data)
            
            # 檢查是否有下一頁
            next_page_token = response.get("nextPageToken")
            if not next_page_token:
                break
                
        except Exception as e:
            logger.error(f"獲取評論失敗 {video_id}: {e}")
            break
    
    # API 返回的是最新→最舊，反轉成最舊→最新（與 yt_crawler.py 一致）
    all_comments.reverse()
    
    return all_comments


def crawl_videos_by_api(
    video_ids: List[str],
    name: str,
    target_type: str = "legislator",
    api_key: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    使用 YouTube API 爬取多個影片的評論
    
    參數：
    - video_ids: 影片 ID 列表
    - name: 目標名稱（用於檔案命名）
    - target_type: 目標類型（legislator, politician, event）
    - api_key: YouTube API 金鑰（如果為 None，從環境變數或檔案讀取）
    
    返回：
    - 影片資料列表，格式與 yt_crawler.py 一致
    """
    if not GOOGLE_API_AVAILABLE:
        logger.error("googleapiclient 未安裝，無法使用 YouTube API")
        return []
    
    # 獲取 API 金鑰
    if api_key is None:
        api_key = "AIzaSyD0dt2TIV6KWqPpANUwewQl1s2JxQ3f2TU"
        if not api_key:
            # 嘗試從檔案讀取
            api_key_file = os.path.join(os.path.dirname(__file__), "youtube_api_key.txt")
            if os.path.exists(api_key_file):
                with open(api_key_file, 'r', encoding='utf-8') as f:
                    api_key = f.read().strip()
    
    if not api_key:
        logger.error("❌ 未提供 YouTube API 金鑰")
        logger.error("請設定環境變數 YOUTUBE_API_KEY 或在 crawler/youtube_api_key.txt 中提供")
        return []
    
    # 建立 YouTube API 服務
    try:
        youtube = googleapiclient.discovery.build("youtube", "v3", developerKey=api_key)
    except Exception as e:
        logger.error(f"❌ 建立 YouTube API 服務失敗: {e}")
        return []
    
    # 儲存路徑（與 yt_crawler.py 一致）
    current_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    output_dir = os.path.join(current_dir, "data", "youtube", target_type)
    os.makedirs(output_dir, exist_ok=True)
    output_file = os.path.join(output_dir, f"{name}.json")
    
    logger.info(f"📺 開始使用 API 爬取 {name} 的 {len(video_ids)} 個YouTube影片評論")
    logger.info(f"📁 儲存路徑: {output_file}")
    
    all_videos_data = []
    
    # 處理每個影片
    for i, video_id in enumerate(video_ids):
        try:
            logger.info(f"🔄 處理影片 {i+1}/{len(video_ids)}: {video_id}")
            
            # 獲取影片資訊
            video_info = get_video_info(youtube, video_id)
            video_url = f"https://www.youtube.com/watch?v={video_id}"
            
            # 獲取評論
            comments = get_comments(youtube, video_id)
            
            # 建立資料結構（與 yt_crawler.py 一致）
            video_data = {
                "影片網址": video_url,
                "影片標題": video_info["title"],
                "頻道名稱": video_info["channelTitle"],
                "留言資料": comments,
                "爬取時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "評論總數": len(comments),
                "回覆總數": sum(len(comment.get('回覆', [])) for comment in comments)
            }
            
            all_videos_data.append(video_data)
            
            # 使用 json_utils 的 append_json_data 函數（與 yt_crawler.py 一致）
            try:
                from crawler.pipeline.json_utils import append_json_data
                append_json_data(output_file, [video_data], unique_key='影片網址')
            except Exception as e:
                logger.warning(f"⚠️ 使用 append_json_data 失敗: {e}，改用直接寫入")
                # 回退方案：讀取現有資料，合併後寫入
                if os.path.exists(output_file):
                    with open(output_file, 'r', encoding='utf-8') as f:
                        existing_data = json.load(f)
                        if isinstance(existing_data, list):
                            # 檢查是否已存在（避免重複）
                            existing_urls = {item.get("影片網址") for item in existing_data}
                            if video_url not in existing_urls:
                                existing_data.append(video_data)
                            all_videos_data = existing_data
                        else:
                            all_videos_data = [existing_data, video_data]
                else:
                    all_videos_data = [video_data]
                
                with open(output_file, 'w', encoding='utf-8') as f:
                    json.dump(all_videos_data, f, ensure_ascii=False, indent=2)
            
            logger.info(f"✅ 完成處理影片 {i+1}/{len(video_ids)}: {video_info['title'][:50]}... ({len(comments)} 個評論)")
            
        except Exception as e:
            logger.error(f"❌ 處理影片 {video_id} 失敗: {e}")
            continue
    
    logger.info(f"✅ 所有影片處理完成，共 {len(all_videos_data)} 個影片")
    logger.info(f"📁 資料已儲存至: {output_file}")
    
    return all_videos_data


def extract_video_id(url_or_id: str) -> str:
    """
    從 URL 或直接 ID 中提取影片 ID
    
    參數：
    - url_or_id: YouTube URL 或直接 ID
    
    返回：
    - 影片 ID
    """
    import re
    # 如果是 URL，提取 ID
    match = re.search(r'[?&]v=([^&]+)', url_or_id)
    if match:
        return match.group(1)
    # 如果已經是 ID，直接返回
    return url_or_id


def parse_args():
    """解析命令行參數"""
    parser = argparse.ArgumentParser(description="YouTube API 爬蟲")
    parser.add_argument("--video-ids", nargs="+", help="影片 ID 或 URL 列表（例如：hbTsNpCg5N4 或 https://www.youtube.com/watch?v=hbTsNpCg5N4）")
    parser.add_argument("--name", required=True, help="目標名稱（用於檔案命名，例如：呂玉玲）")
    parser.add_argument("--target-type", default="legislator", choices=["legislator", "politician", "event"], help="目標類型")
    parser.add_argument("--api-key", default=None, help="YouTube API 金鑰（可選，也可從環境變數或檔案讀取）")
    
    return parser.parse_args()


def main():
    """主函數"""
    args = parse_args()
    
    if not args.video_ids:
        logger.error("❌ 請提供 --video-ids 參數")
        return
    
    # 從 URL 或 ID 中提取影片 ID
    video_ids = [extract_video_id(url_or_id) for url_or_id in args.video_ids]
    logger.info(f"📋 提取到 {len(video_ids)} 個影片 ID: {', '.join(video_ids)}")
    
    # 執行爬取
    results = crawl_videos_by_api(
        video_ids=video_ids,
        name=args.name,
        target_type=args.target_type,
        api_key=args.api_key
    )
    
    if results:
        logger.info(f"✅ 成功爬取 {len(results)} 個影片的資料")
    else:
        logger.error("❌ 爬取失敗")


if __name__ == "__main__":
    main()
