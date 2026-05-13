#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
統一的日誌配置模組
解決多執行緒環境下的 I/O operation on closed file 錯誤
"""

import logging
import os
import threading
from datetime import datetime
from logging.handlers import RotatingFileHandler

# 全域日誌鎖定
_log_lock = threading.Lock()

def setup_thread_safe_logging(log_file: str = None, level: int = logging.INFO) -> logging.Logger:
    """
    設置線程安全的日誌記錄器
    
    Args:
        log_file: 日誌檔案路徑，如果為 None 則使用預設路徑
        level: 日誌級別
        
    Returns:
        配置好的 logger 實例
    """
    with _log_lock:
        # 創建 logger
        logger = logging.getLogger('crawler')
        
        # 避免重複添加 handler
        if logger.handlers:
            return logger
            
        logger.setLevel(level)
        
        # 創建格式器
        formatter = logging.Formatter(
            '%(asctime)s [%(levelname)s] %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        
        # 設置檔案 handler（使用 RotatingFileHandler 避免檔案過大）
        if log_file is None:
            current_dir = os.path.dirname(os.path.abspath(__file__))
            log_file = os.path.join(current_dir, 'crawler.log')
        
        # 確保日誌目錄存在
        log_dir = os.path.dirname(log_file)
        if log_dir and not os.path.exists(log_dir):
            os.makedirs(log_dir, exist_ok=True)
        
        file_handler = RotatingFileHandler(
            log_file, 
            maxBytes=10*1024*1024,  # 10MB
            backupCount=5,
            encoding='utf-8'
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        
        # 設置控制台 handler
        console_handler = logging.StreamHandler()
        console_handler.setLevel(level)
        console_handler.setFormatter(formatter)
        
        # 添加 handlers
        logger.addHandler(file_handler)
        logger.addHandler(console_handler)
        
        # 防止日誌向上傳播到根 logger
        logger.propagate = False
        
        return logger

def get_logger(name: str = None) -> logging.Logger:
    """
    獲取線程安全的 logger 實例
    
    Args:
        name: logger 名稱，如果為 None 則使用 'crawler'
        
    Returns:
        logger 實例
    """
    if name is None:
        name = 'crawler'
    
    # 如果 logger 不存在，先設置它
    logger = logging.getLogger(name)
    if not logger.handlers:
        setup_thread_safe_logging()
    
    return logger

def safe_log(logger: logging.Logger, level: int, message: str, *args, **kwargs):
    """
    安全的日誌記錄函數，避免 I/O operation on closed file 錯誤
    
    Args:
        logger: logger 實例
        level: 日誌級別
        message: 日誌訊息
        *args: 格式化參數
        **kwargs: 額外參數
    """
    try:
        logger.log(level, message, *args, **kwargs)
    except (OSError, ValueError) as e:
        # 如果日誌記錄失敗，嘗試使用 print（最後手段）
        try:
            print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}")
        except:
            pass  # 完全忽略錯誤

# 便利函數
def log_info(logger: logging.Logger, message: str, *args, **kwargs):
    """記錄 INFO 級別日誌"""
    safe_log(logger, logging.INFO, message, *args, **kwargs)

def log_warning(logger: logging.Logger, message: str, *args, **kwargs):
    """記錄 WARNING 級別日誌"""
    safe_log(logger, logging.WARNING, message, *args, **kwargs)

def log_error(logger: logging.Logger, message: str, *args, **kwargs):
    """記錄 ERROR 級別日誌"""
    safe_log(logger, logging.ERROR, message, *args, **kwargs)

def log_debug(logger: logging.Logger, message: str, *args, **kwargs):
    """記錄 DEBUG 級別日誌"""
    safe_log(logger, logging.DEBUG, message, *args, **kwargs)

# 預設 logger 實例
default_logger = setup_thread_safe_logging()
