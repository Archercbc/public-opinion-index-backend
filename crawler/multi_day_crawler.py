#!/usr/bin/env python
# -*- coding: utf-8 -*-

import sys
import os
import subprocess
from datetime import datetime, timedelta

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
        
        print(f"將爬取 {days} 天的資料")
        
        # 對每一天執行爬蟲
        for i in range(1, days + 1):
            target_date = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
            print(f"正在爬取 {target_date} 的資料 ({i} 天前)...")
            
            cmd = [python_cmd, "daily_crawler.py", f"--date={target_date}"] + args
            result = subprocess.run(cmd)
            
            if result.returncode != 0:
                print(f"爬取 {target_date} 的資料失敗，錯誤代碼: {result.returncode}")
                return result.returncode
        
        print("多日爬取完成!")
        return 0
    
    except ValueError:
        print(f"錯誤: 天數必須是一個整數，而不是 '{sys.argv[1]}'")
        return 1
    except Exception as e:
        print(f"執行過程中發生錯誤: {e}")
        return 1

if __name__ == "__main__":
    sys.exit(main())
