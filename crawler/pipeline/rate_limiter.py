#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import time
import threading
from collections import deque
from datetime import datetime, timedelta
import logging

class GeminiRateLimiter:
    """Gemini API 請求限流器"""
    
    def __init__(self, requests_per_minute=15, requests_per_hour=1500, requests_per_day=50):
        self.requests_per_minute = requests_per_minute
        self.requests_per_hour = requests_per_hour
        self.requests_per_day = requests_per_day
        
        # 請求時間記錄
        self.minute_requests = deque()
        self.hour_requests = deque()
        self.day_requests = deque()
        
        # 鎖機制
        self.lock = threading.Lock()
        
        # 統計信息
        self.total_requests = 0
        self.last_request_time = None
        
        # 設置日誌
        self.logger = logging.getLogger(__name__)
        
        # 啟動清理線程
        self._start_cleanup_thread()
    
    def _start_cleanup_thread(self):
        """啟動清理過期請求記錄的線程"""
        def cleanup():
            while True:
                try:
                    time.sleep(60)  # 每分鐘清理一次
                    self._cleanup_expired_requests()
                except Exception as e:
                    self.logger.error(f"清理線程錯誤: {e}")
        
        cleanup_thread = threading.Thread(target=cleanup, daemon=True)
        cleanup_thread.start()
    
    def _cleanup_expired_requests(self):
        """清理過期的請求記錄"""
        now = datetime.now()
        
        with self.lock:
            # 清理分鐘級別的記錄
            while self.minute_requests and (now - self.minute_requests[0]) > timedelta(minutes=1):
                self.minute_requests.popleft()
            
            # 清理小時級別的記錄
            while self.hour_requests and (now - self.hour_requests[0]) > timedelta(hours=1):
                self.hour_requests.popleft()
            
            # 清理天級別的記錄
            while self.day_requests and (now - self.day_requests[0]) > timedelta(days=1):
                self.day_requests.popleft()
    
    def can_make_request(self):
        """檢查是否可以發送請求"""
        now = datetime.now()
        
        with self.lock:
            # 檢查分鐘限額
            if len(self.minute_requests) >= self.requests_per_minute:
                oldest_minute = self.minute_requests[0]
                if (now - oldest_minute) < timedelta(minutes=1):
                    return False
            
            # 檢查小時限額
            if len(self.hour_requests) >= self.requests_per_hour:
                oldest_hour = self.hour_requests[0]
                if (now - oldest_hour) < timedelta(hours=1):
                    return False
            
            # 檢查天限額
            if len(self.day_requests) >= self.requests_per_day:
                oldest_day = self.day_requests[0]
                if (now - oldest_day) < timedelta(days=1):
                    return False
            
            return True
    
    def record_request(self):
        """記錄請求"""
        now = datetime.now()
        
        with self.lock:
            self.minute_requests.append(now)
            self.hour_requests.append(now)
            self.day_requests.append(now)
            self.total_requests += 1
            self.last_request_time = now
    
    def wait_if_needed(self):
        """如果需要等待，則等待適當的時間"""
        while not self.can_make_request():
            # 計算需要等待的時間
            wait_time = self._calculate_wait_time()
            
            if wait_time > 0:
                self.logger.info(f"⏳ 達到限額，等待 {wait_time:.2f} 秒...")
                time.sleep(wait_time)
            else:
                break
    
    def _calculate_wait_time(self):
        """計算需要等待的時間"""
        now = datetime.now()
        
        with self.lock:
            if self.minute_requests:
                oldest_minute = self.minute_requests[0]
                minute_wait = 60 - (now - oldest_minute).total_seconds()
                if minute_wait > 0:
                    return minute_wait
            
            if self.hour_requests:
                oldest_hour = self.hour_requests[0]
                hour_wait = 3600 - (now - oldest_hour).total_seconds()
                if hour_wait > 0:
                    return hour_wait
            
            if self.day_requests:
                oldest_day = self.day_requests[0]
                day_wait = 86400 - (now - oldest_day).total_seconds()
                if day_wait > 0:
                    return day_wait
            
            return 0
    
    def make_request(self, request_func, *args, **kwargs):
        """執行請求（帶限流）"""
        # 等待限額重置
        self.wait_if_needed()
        
        # 記錄請求
        self.record_request()
        
        # 執行實際請求
        try:
            result = request_func(*args, **kwargs)
            self.logger.info(f"✅ 請求成功 (總計: {self.total_requests})")
            return result
        except Exception as e:
            self.logger.error(f"❌ 請求失敗: {e}")
            raise
    
    def get_status(self):
        """獲取當前狀態"""
        now = datetime.now()
        
        with self.lock:
            return {
                'total_requests': self.total_requests,
                'minute_requests': len(self.minute_requests),
                'hour_requests': len(self.hour_requests),
                'day_requests': len(self.day_requests),
                'minute_limit': self.requests_per_minute,
                'hour_limit': self.requests_per_hour,
                'day_limit': self.requests_per_day,
                'last_request_time': self.last_request_time,
                'current_time': now
            }
    
    def print_status(self):
        """打印當前狀態"""
        status = self.get_status()
        
        print("📊 Gemini API 限流器狀態:")
        print("=" * 50)
        print(f"總請求數: {status['total_requests']}")
        print(f"分鐘級別: {status['minute_requests']}/{status['minute_limit']}")
        print(f"小時級別: {status['hour_requests']}/{status['hour_limit']}")
        print(f"天級別: {status['day_requests']}/{status['day_limit']}")
        
        if status['last_request_time']:
            time_diff = (status['current_time'] - status['last_request_time']).total_seconds()
            print(f"上次請求: {time_diff:.1f} 秒前")
        
        # 計算使用率
        minute_usage = (status['minute_requests'] / status['minute_limit']) * 100
        hour_usage = (status['hour_requests'] / status['hour_limit']) * 100
        day_usage = (status['day_requests'] / status['day_limit']) * 100
        
        print(f"分鐘使用率: {minute_usage:.1f}%")
        print(f"小時使用率: {hour_usage:.1f}%")
        print(f"天使用率: {day_usage:.1f}%")
