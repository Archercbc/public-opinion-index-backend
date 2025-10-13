#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分別生成單一平台的分析報告，避免資源競爭
"""

import json
import pandas as pd
import numpy as np
from collections import defaultdict, Counter
import os
from datetime import datetime
import re
import sys

class SinglePlatformAnalyzer:
    def __init__(self, backup_dir="backups/alldata_history"):
        self.backup_dir = backup_dir
        self.platforms = {
            'ptt': 'pttdata',
            'youtube': 'youtube_data', 
            'threads': 'threads'
        }
        
    def load_platform_data(self, platform):
        """載入指定平台的歷史資料"""
        platform_dir = os.path.join(self.backup_dir, self.platforms[platform])
        if not os.path.exists(platform_dir):
            print(f"找不到{platform}資料目錄: {platform_dir}")
            return {}
        
        legislator_data = {}
        
        for filename in os.listdir(platform_dir):
            if filename.endswith('.json') and not filename.startswith('~'):
                # 提取立委姓名
                if platform == 'ptt':
                    legislator_name = filename.replace('ptt_', '').replace('.json', '')
                elif platform == 'youtube':
                    legislator_name = filename.replace('youtube_', '').replace('.json', '')
                elif platform == 'threads':
                    legislator_name = filename.replace('threads_', '').replace('.json', '')
                
                filepath = os.path.join(platform_dir, filename)
                try:
                    with open(filepath, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        legislator_data[legislator_name] = data
                        print(f"載入{platform} {legislator_name}: {len(data)} 筆資料")
                except Exception as e:
                    print(f"載入{filename}失敗: {e}")
        
        return legislator_data
    
    def process_ptt_data(self, data):
        """處理PTT資料"""
        processed_data = []
        
        for item in data:
            # 主留言
            if '用戶' in item and '留言' in item:
                processed_data.append({
                    'user': item['用戶'],
                    'content': item['留言'],
                    'date': item.get('日期', ''),
                    'title': item.get('標題', ''),
                    'label': item.get('標籤', '')
                })
            
            # 回覆留言
            if '回覆' in item:
                for reply in item['回覆']:
                    if '用戶' in reply and '留言' in reply:
                        processed_data.append({
                            'user': reply['用戶'],
                            'content': reply['留言'],
                            'date': reply.get('日期', ''),
                            'title': item.get('標題', ''),
                            'label': '回覆'
                        })
        
        return processed_data
    
    def process_youtube_data(self, data):
        """處理YouTube資料"""
        processed_data = []
        
        for video in data:
            if '留言資料' in video:
                for comment_data in video['留言資料']:
                    # 主留言
                    if '主留言' in comment_data:
                        main_comment = comment_data['主留言']
                        processed_data.append({
                            'user': main_comment.get('用戶名', '').replace('@', ''),
                            'content': main_comment.get('留言內容', ''),
                            'date': main_comment.get('留言時間', ''),
                            'title': video.get('影片標題', ''),
                            'likes': main_comment.get('按讚數', '0')
                        })
                    
                    # 回覆留言
                    if '回覆' in comment_data:
                        for reply in comment_data['回覆']:
                            processed_data.append({
                                'user': reply.get('用戶名', '').replace('@', ''),
                                'content': reply.get('留言內容', ''),
                                'date': reply.get('留言時間', ''),
                                'title': video.get('影片標題', ''),
                                'likes': reply.get('按讚數', '0')
                            })
        
        return processed_data
    
    def process_threads_data(self, data):
        """處理Threads資料"""
        processed_data = []
        
        for post in data:
            # 主貼文
            if '主貼文' in post:
                main_post = post['主貼文']
                processed_data.append({
                    'user': main_post.get('用戶', ''),
                    'content': main_post.get('內容', ''),
                    'date': main_post.get('時間', ''),
                    'title': main_post.get('內容', '')[:50],  # 用內容前50字作為標題
                    'likes': '0'
                })
            
            # 回覆
            if '回覆' in post:
                for reply in post['回覆']:
                    processed_data.append({
                        'user': reply.get('用戶', ''),
                        'content': reply.get('留言', ''),
                        'date': reply.get('時間', ''),
                        'title': main_post.get('內容', '')[:50] if '主貼文' in post else '',
                        'likes': reply.get('按讚數', '0')
                    })
        
        return processed_data
    
    def analyze_legislator_statistics(self, platform, legislator_name, data):
        """分析單一立委的統計資料"""
        if not data:
            return None
            
        # 基本統計
        total_comments = len(data)
        unique_users = len(set(item.get('user', '') for item in data if item.get('user')))
        
        # 計算有效留言數（去除空留言）
        valid_comments = len([item for item in data if item.get('content', '').strip()])
        
        # 用戶留言統計
        user_comment_counts = defaultdict(int)
        user_post_counts = defaultdict(set)  # 記錄用戶參與的貼文數
        total_likes = 0
        
        for item in data:
            user = item.get('user', '')
            if user:
                user_comment_counts[user] += 1
                # 從title中計算跨貼文數
                title = item.get('title', '')
                if title:
                    user_post_counts[user].add(title)
                
                # 計算按讚數（僅YouTube和Threads）
                if platform in ['youtube', 'threads']:
                    likes_str = item.get('likes', '0')
                    try:
                        # 移除逗號和空格，轉換為數字
                        likes_num = int(likes_str.replace(',', '').replace(' ', '')) if likes_str else 0
                        total_likes += likes_num
                    except:
                        total_likes += 0
        
        # 計算用戶統計
        comment_counts = list(user_comment_counts.values())
        avg_comments = np.mean(comment_counts) if comment_counts else 0
        std_comments = np.std(comment_counts) if comment_counts else 0
        median_comments = np.median(comment_counts) if comment_counts else 0
        max_comments = max(comment_counts) if comment_counts else 0
        
        # 用戶分類
        single_comment_users = sum(1 for count in comment_counts if count == 1)
        multiple_comment_users = sum(1 for count in comment_counts if count > 1)
        heavy_users = sum(1 for count in comment_counts if count >= 10)
        super_users = sum(1 for count in comment_counts if count >= 50)
        
        # 跨貼文用戶數
        cross_post_users = len([user for user, posts in user_post_counts.items() if len(posts) > 1])
        
        result = {
            '立委姓名': legislator_name,
            '總留言數': total_comments,
            '有效留言數': valid_comments,
            '獨特用戶數': unique_users,
            '用戶平均留言數': round(avg_comments, 2),
            '用戶留言標準差': round(std_comments, 2),
            '用戶留言中位數': round(median_comments, 2),
            '最活躍用戶留言數': max_comments,
            '單次留言用戶數': single_comment_users,
            '多次留言用戶數': multiple_comment_users,
            '重度用戶數(≥10次)': heavy_users,
            '超級用戶數(≥50次)': super_users,
            '跨貼文用戶數': cross_post_users
        }
        
        # 為YouTube和Threads添加按讚數
        if platform in ['youtube', 'threads']:
            result['總按讚數'] = total_likes
        
        return result
    
    def generate_user_ranking(self, platform, legislator_name, data):
        """生成用戶排名表"""
        if not data:
            return []
            
        user_comment_counts = defaultdict(int)
        user_post_counts = defaultdict(set)
        
        for item in data:
            user = item.get('user', '')
            if user:
                user_comment_counts[user] += 1
                title = item.get('title', '')
                if title:
                    user_post_counts[user].add(title)
        
        # 排序用戶
        sorted_users = sorted(user_comment_counts.items(), key=lambda x: x[1], reverse=True)
        
        ranking_data = []
        for rank, (user, comment_count) in enumerate(sorted_users, 1):
            post_count = len(user_post_counts[user]) if user_post_counts[user] else 1
            ranking_data.append({
                '立委姓名': legislator_name,
                '排名': rank,
                '用戶名稱': user,
                '留言次數': comment_count,
                '跨貼文數': post_count
            })
        
        return ranking_data
    
    def generate_cross_legislator_analysis(self, platform, processed_data):
        """生成跨立委分析"""
        # 按用戶分組，計算跨立委活動
        user_legislator_map = defaultdict(set)
        user_comment_counts = defaultdict(int)
        user_dates = defaultdict(set)
        user_likes = defaultdict(int)
        
        for legislator_name, data in processed_data.items():
            for item in data:
                user = item.get('user', '')
                date = item.get('date', '')
                likes_str = item.get('likes', '0')
                
                if user:
                    user_legislator_map[user].add(legislator_name)
                    user_comment_counts[user] += 1
                    if date:
                        user_dates[user].add(date)
                    
                    # 計算按讚數（僅YouTube和Threads）
                    if platform in ['youtube', 'threads']:
                        try:
                            likes_num = int(likes_str.replace(',', '').replace(' ', '')) if likes_str else 0
                            user_likes[user] += likes_num
                        except:
                            user_likes[user] += 0
        
        # 按參與立委數分組
        participation_groups = defaultdict(list)
        
        for user, legislators in user_legislator_map.items():
            legislator_count = len(legislators)
            legislators_list = list(legislators)
            main_legislator = legislators_list[0] if legislators_list else ''
            
            result = {
                '用戶名稱': user,
                '參與立委數': legislator_count,
                '總留言數': user_comment_counts[user],
                '主要活動立委': main_legislator,
                '立委分布': ', '.join(legislators_list),
                '參與立委': ', '.join(legislators_list),
                '活動日期數': len(user_dates[user]),
                '時間資訊': f"{min(user_dates[user])} - {max(user_dates[user])}" if user_dates[user] else '',
                '最早活動': min(user_dates[user]) if user_dates[user] else '',
                '最晚活動': max(user_dates[user]) if user_dates[user] else ''
            }
            
            # 為YouTube和Threads添加按讚數
            if platform in ['youtube', 'threads']:
                result['總按讚數'] = user_likes[user]
            
            participation_groups[legislator_count].append(result)
        
        return participation_groups

    def generate_platform_excel(self, platform):
        """生成單一平台的Excel報告"""
        print(f"正在生成{platform.upper()}平台分析報告...")
        
        # 載入平台資料
        raw_data = self.load_platform_data(platform)
        if not raw_data:
            print(f"沒有找到{platform}資料")
            return
        
        # 處理資料
        processed_data = {}
        for legislator_name, data in raw_data.items():
            if platform == 'ptt':
                processed_data[legislator_name] = self.process_ptt_data(data)
            elif platform == 'youtube':
                processed_data[legislator_name] = self.process_youtube_data(data)
            elif platform == 'threads':
                processed_data[legislator_name] = self.process_threads_data(data)
        
        # 生成統計資料
        platform_stats = []
        all_user_rankings = []
        
        for legislator_name, data in processed_data.items():
            # 統計資料
            stats = self.analyze_legislator_statistics(platform, legislator_name, data)
            if stats:
                platform_stats.append(stats)
            
            # 用戶排名 - 限制數量
            rankings = self.generate_user_ranking(platform, legislator_name, data)
            # 只取前1000筆避免檔案過大
            all_user_rankings.extend(rankings[:1000])
        
        # 創建Excel檔案
        filename = f'{platform.upper()}用戶發言分析.xlsx'
        try:
            with pd.ExcelWriter(filename, engine='openpyxl') as writer:
                # 第一章：立委統計總表
                if platform_stats:
                    df_stats = pd.DataFrame(platform_stats)
                    df_stats.to_excel(writer, sheet_name='立委統計總表', index=False)
                
                # 第二章：用戶排名表
                if all_user_rankings:
                    df_rankings = pd.DataFrame(all_user_rankings)
                    df_rankings.to_excel(writer, sheet_name='用戶排名表', index=False)
            
            print(f"{platform.upper()}用戶發言分析報告已生成: {filename}")
        except Exception as e:
            print(f"生成{platform}用戶發言分析報告時發生錯誤: {e}")
            import traceback
            traceback.print_exc()
        
        # 生成跨立委分析報告
        try:
            cross_legislator_groups = self.generate_cross_legislator_analysis(platform, processed_data)
            
            if cross_legislator_groups:
                cross_filename = f'{platform.upper()}跨立委用戶分析報告.xlsx'
                with pd.ExcelWriter(cross_filename, engine='openpyxl') as writer:
                    # 總表
                    all_cross_data = []
                    for group_data in cross_legislator_groups.values():
                        all_cross_data.extend(group_data)
                    
                    if all_cross_data:
                        df_all = pd.DataFrame(all_cross_data)
                        # 限制行數避免檔案過大
                        if len(df_all) > 10000:
                            df_all = df_all.head(10000)
                        df_all.to_excel(writer, sheet_name='跨立委分析總表', index=False)
                    
                    # 按參與立委數分組的工作表 - 只處理前5個分組
                    count = 0
                    for participation_count, group_data in cross_legislator_groups.items():
                        if group_data and count < 5:  # 限制工作表數量
                            df_group = pd.DataFrame(group_data)
                            # 限制每組行數
                            if len(df_group) > 5000:
                                df_group = df_group.head(5000)
                            sheet_name = f'參與{participation_count}立委'
                            df_group.to_excel(writer, sheet_name=sheet_name, index=False)
                            count += 1
                
                print(f"{platform.upper()}跨立委分析報告已生成: {cross_filename}")
        except Exception as e:
            print(f"生成{platform}跨立委分析報告時發生錯誤: {e}")
            import traceback
            traceback.print_exc()

def main():
    if len(sys.argv) != 2:
        print("使用方法: python generate_single_platform.py <platform>")
        print("支援的平台: ptt, youtube, threads")
        return
    
    platform = sys.argv[1].lower()
    if platform not in ['ptt', 'youtube', 'threads']:
        print("不支援的平台，請使用: ptt, youtube, threads")
        return
    
    analyzer = SinglePlatformAnalyzer()
    analyzer.generate_platform_excel(platform)

if __name__ == "__main__":
    main()
