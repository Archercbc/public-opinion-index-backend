#!/usr/bin/env python
# -*- coding: utf-8 -*-

import sys
import os
import subprocess
from datetime import datetime, timedelta
import time
import logging
import traceback  # 用於錯誤追蹤

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('multi_day_crawler.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('multi_day_crawler')

def main():
    """
    多天爬取腳本，用於批量爬取指定天數的資料
    用法: python multi_day_crawler.py <天數> <Python命令路徑> [參數...]
    """
    if len(sys.argv) < 3:
        print("用法: python multi_day_crawler.py <天數> <Python命令路徑> [參數...]")
        return 1
    
    try:
        # 獲取爬取天數
        days = int(sys.argv[1])
        python_cmd = sys.argv[2]
        args = sys.argv[3:]
        
        logger.info(f"將爬取 {days} 天的資料")
        logger.info(f"Python 路徑: {python_cmd}")
        logger.info(f"參數: {' '.join(args)}")
        
        # 限制同時執行的爬蟲程序數量
        max_concurrent_processes = 4  # 最多同時執行4個爬蟲進程
        active_processes = []
        
        # 對每一天執行爬蟲
        for i in range(1, days + 1):
            target_date = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
            logger.info(f"正在爬取 {target_date} 的資料 ({i} 天前)...")
            
            # 設置每位立委的平台執行順序，確保每次只執行一個平台
            # --ptt --skip-fb --skip-yt --skip-threads
            ptt_cmd = [python_cmd, "daily_crawler.py", f"--date={target_date}", "--ptt", "--skip-fb", "--skip-yt", "--skip-threads"] + args
            # --yt --skip-fb --skip-ptt --skip-threads
            yt_cmd = [python_cmd, "daily_crawler.py", f"--date={target_date}", "--yt", "--skip-fb", "--skip-ptt", "--skip-threads"] + args
            # --threads --skip-fb --skip-yt --skip-ptt
            threads_cmd = [python_cmd, "daily_crawler.py", f"--date={target_date}", "--threads", "--skip-fb", "--skip-yt", "--skip-ptt"] + args
            
            # 按順序執行各個平台爬蟲，確保一次只執行一個平台
            # 先執行PTT爬蟲並等待完成
            logger.info(f"開始執行 {target_date} 的 PTT 爬蟲...")
            ptt_result = subprocess.run(ptt_cmd)
            if ptt_result.returncode != 0:
                logger.error(f"爬取 {target_date} 的 PTT 資料失敗，錯誤代碼: {ptt_result.returncode}")
            else:
                logger.info(f"完成爬取 {target_date} 的 PTT 資料")
                
            # 每個平台爬取完成後執行資料合併
            if "--merge-after-each" in args:
                current_dir = os.path.dirname(os.path.abspath(__file__))
                merge_script_path = os.path.join(current_dir, 'merge_all_data.py')
                merge_cmd = [python_cmd, merge_script_path, "--source", "ptt"]
                logger.info(f"合併 {target_date} 的 PTT 資料...")
                try:
                    # 設置環境變數解決編碼問題
                    my_env = os.environ.copy()
                    my_env["PYTHONIOENCODING"] = "utf-8"
                    merge_result = subprocess.run(merge_cmd, env=my_env)
                    if merge_result.returncode != 0:
                        logger.error(f"合併 PTT 資料失敗，錯誤代碼: {merge_result.returncode}")
                    else:
                        logger.info(f"成功合併 PTT 資料")
                except Exception as e:
                    logger.error(f"合併 PTT 資料時出錯: {e}")
            
            # 暫停一段時間後再執行下一個平台
            logger.info("暫停 10 秒後開始爬取 YouTube 資料...")
            time.sleep(1.5)
            
            # 再執行YouTube爬蟲並等待完成
            logger.info(f"開始執行 {target_date} 的 YouTube 爬蟲...")
            yt_result = subprocess.run(yt_cmd)
            if yt_result.returncode != 0:
                logger.error(f"爬取 {target_date} 的 YouTube 資料失敗，錯誤代碼: {yt_result.returncode}")
            else:
                logger.info(f"完成爬取 {target_date} 的 YouTube 資料")
            
            # 每個平台爬取完成後執行資料合併
            if "--merge-after-each" in args:
                current_dir = os.path.dirname(os.path.abspath(__file__))
                merge_script_path = os.path.join(current_dir, 'merge_all_data.py')
                merge_cmd = [python_cmd, merge_script_path, "--source", "youtube"]
                logger.info(f"合併 {target_date} 的 YouTube 資料...")
                try:
                    # 設置環境變數解決編碼問題
                    my_env = os.environ.copy()
                    my_env["PYTHONIOENCODING"] = "utf-8"
                    merge_result = subprocess.run(merge_cmd, env=my_env)
                    if merge_result.returncode != 0:
                        logger.error(f"合併 YouTube 資料失敗，錯誤代碼: {merge_result.returncode}")
                    else:
                        logger.info(f"成功合併 YouTube 資料")
                except Exception as e:
                    logger.error(f"合併 YouTube 資料時出錯: {e}")
            
            # 暫停一段時間後再執行下一個平台
            logger.info("暫停 10 秒後開始爬取 Threads 資料...")
            time.sleep(1.5)
            
            # 最後執行Threads爬蟲並等待完成
            logger.info(f"開始執行 {target_date} 的 Threads 爬蟲...")
            threads_result = subprocess.run(threads_cmd)
            if threads_result.returncode != 0:
                logger.error(f"爬取 {target_date} 的 Threads 資料失敗，錯誤代碼: {threads_result.returncode}")
            else:
                logger.info(f"完成爬取 {target_date} 的 Threads 資料")
                
            # 每個平台爬取完成後執行資料合併
            if "--merge-after-each" in args:
                current_dir = os.path.dirname(os.path.abspath(__file__))
                merge_script_path = os.path.join(current_dir, 'merge_all_data.py')
                merge_cmd = [python_cmd, merge_script_path, "--source", "threads"]
                logger.info(f"合併 {target_date} 的 Threads 資料...")
                try:
                    # 設置環境變數解決編碼問題
                    my_env = os.environ.copy()
                    my_env["PYTHONIOENCODING"] = "utf-8"
                    merge_result = subprocess.run(merge_cmd, env=my_env)
                    if merge_result.returncode != 0:
                        logger.error(f"合併 Threads 資料失敗，錯誤代碼: {merge_result.returncode}")
                    else:
                        logger.info(f"成功合併 Threads 資料")
                except Exception as e:
                    logger.error(f"合併 Threads 資料時出錯: {e}")
            
            logger.info(f"完成爬取 {target_date} 的所有資料")
            
            # 每天爬取完成後，執行合併
            current_dir = os.path.dirname(os.path.abspath(__file__))
            merge_script_path = os.path.join(current_dir, 'merge_all_data.py')
            merge_cmd = [python_cmd, merge_script_path]
            logger.info(f"合併 {target_date} 的資料...")
            try:
                # 設置環境變數解決編碼問題
                my_env = os.environ.copy()
                my_env["PYTHONIOENCODING"] = "utf-8"
                merge_result = subprocess.run(merge_cmd, env=my_env)
                if merge_result.returncode != 0:
                    logger.error(f"合併 {target_date} 的資料失敗，錯誤代碼: {merge_result.returncode}")
                else:
                    logger.info(f"成功合併 {target_date} 的資料")
            except Exception as e:
                logger.error(f"合併 {target_date} 的資料時出錯: {e}")
                logger.error(traceback.format_exc())
            
            # 每天處理後暫停一下，避免連續發送太多請求
            logger.info(f"暫停30秒後繼續處理下一天...")
            time.sleep(1.5)
        
        logger.info("多日爬取完成!")
        return 0
    
    except ValueError:
        print(f"錯誤: 天數必須是一個整數，而不是 '{sys.argv[1]}'")
        return 1
    except Exception as e:
        print(f"執行過程中發生錯誤: {e}")
        return 1

if __name__ == "__main__":
    sys.exit(main())
