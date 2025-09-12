#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
WebDriver 池管理器 - 修復版本
解決 renderer 連接問題，支援多執行緒穩定爬取
"""

import os
import sys
import time
import threading
import subprocess
import platform
import tempfile
import shutil
import random
from queue import Queue, Empty
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import SessionNotCreatedException, WebDriverException
from webdriver_manager.chrome import ChromeDriverManager
from contextlib import contextmanager

class WebDriverPool:
    """修復版本的 WebDriver 池管理器"""
    
    def __init__(self, max_instances=6, headless=True):
        """
        初始化 WebDriver 池
        
        Args:
            max_instances: 最大 WebDriver 實例數 (設為6以支援多執行緒)
            headless: 是否使用無頭模式
        """
        self.max_instances = max_instances
        self.headless = headless
        self.pool = Queue(maxsize=max_instances)
        self.active_drivers = set()
        self.lock = threading.Lock()
        self.created_count = 0
        
        # 啟動時強制清理所有 Chrome 進程
        self.force_kill_chrome_processes()
        
        print(f"🏊 修復版 WebDriver 池初始化完成，最大實例數: {max_instances}")
    
    def force_kill_chrome_processes(self):
        """強制終止所有 Chrome 相關進程"""
        try:
            system = platform.system()
            killed_count = 0
            
            if system == "Windows":
                # Windows 系統：強制終止所有 Chrome 相關進程
                chrome_processes = [
                    'chrome.exe', 'chromedriver.exe', 'chrome-win32.exe',
                    'chrome-win64.exe', 'chrome-win.exe'
                ]
                
                for process_name in chrome_processes:
                    try:
                        result = subprocess.run(
                            ['taskkill', '/f', '/im', process_name], 
                            capture_output=True, 
                            check=False,
                            timeout=10
                        )
                        if result.returncode == 0:
                            killed_count += 1
                    except:
                        pass
                        
            elif system in ["Linux", "Darwin"]:  # Linux 或 macOS
                try:
                    subprocess.run(['pkill', '-9', '-f', 'chrome'], 
                                 capture_output=True, check=False, timeout=10)
                    subprocess.run(['pkill', '-9', '-f', 'chromedriver'], 
                                 capture_output=True, check=False, timeout=10)
                    killed_count += 1
                except:
                    pass
            
            print(f"🧹 強制清理完成，終止了 {killed_count} 個 Chrome 進程")
            time.sleep(3)  # 等待進程完全結束
            
        except Exception as e:
            print(f"⚠️ 進程清理時出錯: {e}")
    
    def _create_driver(self, proxy=None, headless=None, thread_id=None):
        """創建新的 WebDriver 實例 - 修復版本"""
        temp_dir = None
        try:
            # 設定 Chrome 選項
            chrome_options = Options()
            
            # 基本設定
            if headless is None:
                headless = self.headless
                
            if headless:
                chrome_options.add_argument('--headless=new')  # 使用新版 headless
                print(f"使用新版 headless 模式 (執行緒 {thread_id})")
            else:
                print(f"使用非 headless 模式 (執行緒 {thread_id})")
            
            # 🚨 代理支持
            if proxy:
                chrome_options.add_argument(f'--proxy-server={proxy}')
                print(f"🌐 使用代理: {proxy}")
            
            # 音頻靜音設定
            chrome_options.add_argument('--mute-audio')
            chrome_options.add_argument('--disable-audio')
            chrome_options.add_argument('--disable-audio-output')
            chrome_options.add_argument('--disable-sound')
            chrome_options.add_argument('--autoplay-policy=no-user-gesture-required')
            
            # 🔥 核心穩定性設定 - 模擬真實瀏覽器
            chrome_options.add_argument('--no-sandbox')
            chrome_options.add_argument('--disable-dev-shm-usage')
            chrome_options.add_argument('--disable-gpu')
            chrome_options.add_argument('--disable-extensions')
            chrome_options.add_argument('--disable-infobars')
            chrome_options.add_argument('--disable-notifications')
            
            # 🔥 反爬蟲設定 - 關鍵反偵測選項
            chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
            chrome_options.add_experimental_option('useAutomationExtension', False)
            chrome_options.add_argument('--disable-blink-features=AutomationControlled')
            
            # 🔥 模擬真實瀏覽器行為
            chrome_options.add_argument('--start-maximized')  # 最大化視窗
            chrome_options.add_argument('--window-size=1920,1080')
            
            # 🔥 記憶體優化設定
            chrome_options.add_argument('--memory-pressure-off')
            chrome_options.add_argument('--max_old_space_size=2048')
            
            # 🔥 設定真實的 User-Agent - 使用最新的 Chrome 版本
            user_agents = [
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"
            ]
            selected_ua = random.choice(user_agents)
            chrome_options.add_argument(f'user-agent={selected_ua}')
            
            # 🚨 關鍵修復：設定唯一的 remote-debugging-port
            if thread_id is not None:
                port = 9222 + (thread_id % 1000)  # 確保端口不衝突
                chrome_options.add_argument(f'--remote-debugging-port={port}')
                print(f"🔌 執行緒 {thread_id} 使用調試端口: {port}")
            
            # 🚨 關鍵修復：設定臨時目錄
            try:
                temp_dir = tempfile.mkdtemp(prefix=f"chrome_pool_{thread_id or 'main'}_")
                chrome_options.add_argument(f'--user-data-dir={temp_dir}')
                chrome_options.add_argument(f'--disk-cache-dir={os.path.join(temp_dir, "cache")}')
                print(f"📁 執行緒 {thread_id} 使用臨時目錄: {temp_dir}")
            except Exception as e:
                print(f"⚠️ 臨時目錄創建失敗: {e}")
            
            # 🔥 基本功能設定 - 保持瀏覽器正常行為
            chrome_options.add_argument('--disable-default-apps')
            chrome_options.add_argument('--disable-popup-blocking')
            
            # 🚨 網路優化設定 - 減少網路流量
            chrome_options.add_argument('--disable-images')  # 禁用圖片載入
            chrome_options.add_argument('--disable-plugins')  # 禁用插件
            chrome_options.add_argument('--disable-background-timer-throttling')
            chrome_options.add_argument('--disable-renderer-backgrounding')
            chrome_options.add_argument('--disable-backgrounding-occluded-windows')
            chrome_options.add_argument('--disable-ipc-flooding-protection')
            
            # 🔥 媒體設定 - 適度設定，避免過度限制
            prefs = {
                "profile.default_content_setting_values.media_stream": 2,
                "profile.default_content_settings.popups": 0,
                "profile.default_content_setting_values.notifications": 2,
                "profile.managed_default_content_settings.images": 2,  # 禁用圖片
                "profile.default_content_setting_values.plugins": 2,  # 禁用插件
            }
            chrome_options.add_experimental_option("prefs", prefs)
            
            # 建立 WebDriver - 使用本地 ChromeDriver 避免網路下載
            try:
                # 嘗試使用本地 ChromeDriver
                service = Service()  # 不指定路徑，讓 Selenium 自動尋找
                driver = webdriver.Chrome(service=service, options=chrome_options)
            except Exception as e:
                print(f"⚠️ 本地 ChromeDriver 不可用，嘗試下載: {e}")
                # 如果本地不可用，才使用 WebDriverManager
                service = Service(ChromeDriverManager().install())
                driver = webdriver.Chrome(service=service, options=chrome_options)
            
            # 存儲臨時目錄以便清理
            driver._temp_dir = temp_dir
            driver._thread_id = thread_id
            
            # 注入 JavaScript 隱藏 WebDriver 特徵
            driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            driver.execute_script("Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]})")
            driver.execute_script("Object.defineProperty(navigator, 'languages', {get: () => ['zh-TW', 'zh', 'en-US', 'en']})")
            driver.execute_script("Object.defineProperty(navigator, 'platform', {get: () => 'Win32'})")
            
            # 設定超時
            driver.set_page_load_timeout(30)
            driver.implicitly_wait(15)
            
            self.created_count += 1
            print(f"🚗 執行緒 {thread_id} 成功創建 WebDriver 實例 #{self.created_count}")
            
            return driver
            
        except SessionNotCreatedException as e:
            print(f"❌ 執行緒 {thread_id} SessionNotCreatedException: {e}")
            # 清理臨時目錄
            if temp_dir and os.path.exists(temp_dir):
                try:
                    shutil.rmtree(temp_dir, ignore_errors=True)
                except:
                    pass
            raise
        except Exception as e:
            print(f"❌ 執行緒 {thread_id} 創建 WebDriver 失敗: {e}")
            # 清理臨時目錄
            if temp_dir and os.path.exists(temp_dir):
                try:
                    shutil.rmtree(temp_dir, ignore_errors=True)
                except:
                    pass
            raise
    
    @contextmanager
    def get_driver(self, proxy=None, thread_id=None, headless=None):
        """
        獲取 WebDriver 實例 (上下文管理器)
        """
        driver = None
        temp_dir = None
        
        try:
            # 嘗試從池中獲取
            try:
                driver = self.pool.get_nowait()
                print(f"♻️ 執行緒 {thread_id} 從池中獲取 WebDriver")
            except Empty:
                # 池為空，檢查是否可以創建新實例
                with self.lock:
                    current_active = len(self.active_drivers)
                    print(f"🔍 執行緒 {thread_id} 當前活躍驅動數: {current_active}/{self.max_instances}")

                    if current_active < self.max_instances:
                        driver = self._create_driver(proxy, headless, thread_id)
                        temp_dir = getattr(driver, '_temp_dir', None)
                        print(f"🆕 執行緒 {thread_id} 創建新 WebDriver，總數: {current_active + 1}/{self.max_instances}")
                    else:
                        # 等待可用實例
                        print(f"⏳ 執行緒 {thread_id} 等待可用的 WebDriver...")
                        try:
                            driver = self.pool.get(timeout=15)
                            temp_dir = getattr(driver, '_temp_dir', None)
                        except Empty:
                            # 如果等待超時，強制清理並重新創建
                            print(f"⚠️ 執行緒 {thread_id} 等待超時，強制清理WebDriver池...")
                            self._force_cleanup()
                            driver = self._create_driver(proxy, headless, thread_id)
                            temp_dir = getattr(driver, '_temp_dir', None)
            
            # 記錄活躍驅動
            with self.lock:
                self.active_drivers.add(driver)
            
            yield driver
            
        except Exception as e:
            print(f"❌ 執行緒 {thread_id} WebDriver 使用時出錯: {e}")
            
            # 如果出錯，嘗試重新創建
            if driver:
                try:
                    driver.quit()
                except:
                    pass
                driver = None
            raise
            
        finally:
            # 歸還到池中
            if driver:
                with self.lock:
                    self.active_drivers.discard(driver)
                
                try:
                    # 檢查驅動是否仍然可用
                    if self._is_driver_healthy(driver):
                        self.pool.put_nowait(driver)
                        print(f"🔄 執行緒 {thread_id} WebDriver 歸還到池中")
                    else:
                        # 驅動不健康，關閉它
                        try:
                            driver.quit()
                            print(f"🗑️ 執行緒 {thread_id} 不健康的 WebDriver 已關閉")
                        except:
                            pass
                        # 清理臨時目錄
                        if temp_dir and os.path.exists(temp_dir):
                            try:
                                shutil.rmtree(temp_dir, ignore_errors=True)
                            except:
                                pass
                except:
                    # 驅動已損壞，關閉它
                    try:
                        driver.quit()
                        print(f"🗑️ 執行緒 {thread_id} 損壞的 WebDriver 已關閉")
                    except:
                        pass
                    # 清理臨時目錄
                    if temp_dir and os.path.exists(temp_dir):
                        try:
                            shutil.rmtree(temp_dir, ignore_errors=True)
                        except:
                            pass
    
    def _force_cleanup(self):
        """強制清理所有WebDriver實例"""
        print("🧹 強制清理 WebDriver 池...")

        # 清理池中的實例
        while not self.pool.empty():
            try:
                driver = self.pool.get_nowait()
                self._cleanup_driver(driver)
            except:
                pass

        # 清理活躍實例
        with self.lock:
            for driver in list(self.active_drivers):
                try:
                    self._cleanup_driver(driver)
                except:
                    pass
            self.active_drivers.clear()

        print("✅ 強制清理完成，重置WebDriver池")

    def _cleanup_driver(self, driver):
        """清理單個 WebDriver 實例"""
        try:
            # 清理臨時目錄
            temp_dir = getattr(driver, '_temp_dir', None)
            thread_id = getattr(driver, '_thread_id', 'unknown')
            
            if temp_dir and os.path.exists(temp_dir):
                try:
                    shutil.rmtree(temp_dir, ignore_errors=True)
                    print(f"🧹 執行緒 {thread_id} 臨時目錄已清理: {temp_dir}")
                except:
                    pass
            
            # 關閉驅動
            driver.quit()
        except:
            pass

    def _is_driver_healthy(self, driver):
        """檢查WebDriver是否健康可用"""
        try:
            # 檢查session是否有效
            session_id = driver.session_id
            if not session_id:
                return False
            
            # 嘗試獲取當前URL（輕量級操作）
            driver.current_url
            
            return True
        except Exception as e:
            thread_id = getattr(driver, '_thread_id', 'unknown')
            print(f"🏥 執行緒 {thread_id} WebDriver健康檢查失敗: {e}")
            return False

    def close_all(self):
        """關閉所有 WebDriver 實例"""
        print("🛑 關閉所有 WebDriver 實例...")

        # 關閉池中的實例
        while not self.pool.empty():
            try:
                driver = self.pool.get_nowait()
                self._cleanup_driver(driver)
            except:
                pass

        # 關閉活躍的實例
        with self.lock:
            for driver in list(self.active_drivers):
                try:
                    self._cleanup_driver(driver)
                except:
                    pass

            self.active_drivers.clear()
            self.created_count = 0
        
        # 最終清理
        self.force_kill_chrome_processes()
    
    def get_status(self):
        """獲取池狀態"""
        with self.lock:
            return {
                'pool_size': self.pool.qsize(),
                'active_drivers': len(self.active_drivers),
                'total_created': self.created_count,
                'max_instances': self.max_instances
            }

# 全域池實例
_global_pool = None
_pool_lock = threading.Lock()

def get_global_pool(max_instances=6, headless=True):
    """獲取全域 WebDriver 池"""
    global _global_pool
    with _pool_lock:
        if _global_pool is None:
            _global_pool = WebDriverPool(max_instances=max_instances, headless=headless)
        return _global_pool

def close_global_pool():
    """關閉全域池"""
    global _global_pool
    with _pool_lock:
        if _global_pool:
            _global_pool.close_all()
            _global_pool = None

# 測試用
if __name__ == "__main__":
    import time
    
    print("🧪 測試修復版 WebDriver 池...")
    
    # 創建池
    pool = WebDriverPool(max_instances=6, headless=True)
    
    # 測試獲取和歸還
    def test_worker(worker_id):
        try:
            with pool.get_driver(thread_id=worker_id) as driver:
                print(f"Worker {worker_id}: 獲取到 WebDriver")
                driver.get("https://www.google.com")
                print(f"Worker {worker_id}: 頁面標題 = {driver.title}")
                time.sleep(2)
                print(f"Worker {worker_id}: 完成")
        except Exception as e:
            print(f"Worker {worker_id}: 失敗 - {e}")
    
    # 並行測試
    import threading
    threads = []
    for i in range(6):
        t = threading.Thread(target=test_worker, args=(i,))
        threads.append(t)
        t.start()
    
    for t in threads:
        t.join()
    
    print(f"池狀態: {pool.get_status()}")
    pool.close_all()
    print("測試完成")
