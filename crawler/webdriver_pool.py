#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
WebDriver 池管理器
提供 Chrome WebDriver 實例池，支援多線程安全操作
"""

import os
import sys
import time
import threading
import subprocess
import platform
from queue import Queue, Empty
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from contextlib import contextmanager

class WebDriverPool:
    """WebDriver 池管理器"""
    
    def __init__(self, max_instances=6, headless=True):
        """
        初始化 WebDriver 池
        
        Args:
            max_instances: 最大 WebDriver 實例數 (更新預設值：3→6)
            headless: 是否使用無頭模式
        """
        self.max_instances = max_instances
        self.headless = headless
        self.pool = Queue(maxsize=max_instances)
        self.active_drivers = set()
        self.lock = threading.Lock()
        self.created_count = 0
        
        # 啟動時清理殘留進程
        self.cleanup_zombie_processes()
        
        print(f"🏊 WebDriver 池初始化完成，最大實例數: {max_instances}")
    
    def cleanup_zombie_processes(self):
        """清理殘留的 Chrome 和 ChromeDriver 進程"""
        try:
            system = platform.system()
            if system == "Windows":
                # Windows 系統清理
                subprocess.run(['taskkill', '/f', '/im', 'chrome.exe'], 
                             capture_output=True, check=False)
                subprocess.run(['taskkill', '/f', '/im', 'chromedriver.exe'], 
                             capture_output=True, check=False)
            elif system in ["Linux", "Darwin"]:  # Linux 或 macOS
                subprocess.run(['pkill', '-f', 'chrome'], 
                             capture_output=True, check=False)
                subprocess.run(['pkill', '-f', 'chromedriver'], 
                             capture_output=True, check=False)
            
            print("🧹 殭屍進程清理完成")
            time.sleep(2)  # 等待進程完全結束
            
        except Exception as e:
            print(f"⚠️  進程清理時出錯: {e}")
    
    def _create_driver(self, proxy=None):
        """創建新的 WebDriver 實例 - 加強穩定性配置"""
        try:
            # 設定 Chrome 選項
            chrome_options = Options()
            
            # 基本設定
            if self.headless:
                chrome_options.add_argument('--headless')
                print("使用headless模式")
            else:
                print("使用非headless模式 (可見瀏覽器)")
            
            # 🚨 新增：代理支持
            if proxy:
                chrome_options.add_argument(f'--proxy-server={proxy}')
                print(f"🌐 使用代理: {proxy}")
            
            # 🔇 强化静音设置 - 确保完全静音
            chrome_options.add_argument("--mute-audio")              # 静音所有音频
            chrome_options.add_argument("--disable-audio")          # 禁用音频系统  
            chrome_options.add_argument("--disable-audio-output")   # 禁用音频输出
            chrome_options.add_argument("--disable-sound")          # 禁用声音
            chrome_options.add_argument("--autoplay-policy=no-user-gesture-required")  # 禁用自动播放
            chrome_options.add_argument("--disable-background-media") # 禁用后台媒体
            chrome_options.add_argument("--disable-media-stream")   # 禁用媒体流
            
            # 核心穩定性優化選項
            chrome_options.add_argument('--no-sandbox')
            chrome_options.add_argument('--disable-dev-shm-usage')
            chrome_options.add_argument('--disable-gpu')
            chrome_options.add_argument('--disable-extensions')
            chrome_options.add_argument('--disable-infobars')
            chrome_options.add_argument('--disable-notifications')
            chrome_options.add_argument("--window-size=1920,1080")
            
            # 性能和穩定性優化
            chrome_options.add_argument('--disable-background-timer-throttling')
            chrome_options.add_argument('--disable-backgrounding-occluded-windows')
            chrome_options.add_argument('--disable-renderer-backgrounding')
            chrome_options.add_argument('--disable-features=TranslateUI')
            chrome_options.add_argument('--disable-ipc-flooding-protection')
            chrome_options.add_argument('--disable-site-isolation-trials')

            # 靜默日誌和錯誤抑制
            chrome_options.add_argument('--log-level=3')
            chrome_options.add_argument('--silent')
            chrome_options.add_argument('--disable-logging')
            chrome_options.add_argument('--disable-gpu-logging')
            chrome_options.add_argument('--disable-software-rasterizer')
            chrome_options.add_experimental_option('excludeSwitches', ['enable-logging'])
            chrome_options.add_experimental_option('useAutomationExtension', False)

            # 抑制WebGL和GPU相關錯誤
            chrome_options.add_argument('--disable-webgl')
            chrome_options.add_argument('--disable-webgl2')
            chrome_options.add_argument('--disable-3d-apis')
            chrome_options.add_argument('--disable-accelerated-2d-canvas')
            chrome_options.add_argument('--disable-accelerated-jpeg-decoding')
            chrome_options.add_argument('--disable-accelerated-mjpeg-decode')
            chrome_options.add_argument('--disable-accelerated-video-decode')
            
            # 記憶體優化 - 更激進的設定以支持更多實例
            chrome_options.add_argument('--memory-pressure-off')
            chrome_options.add_argument('--max_old_space_size=2048')  # 減少記憶體限制：4096→2048
            chrome_options.add_argument('--disable-background-networking')
            chrome_options.add_argument('--aggressive-cache-discard')
            
            # 新增穩定性配置
            chrome_options.add_argument('--disable-web-security')
            chrome_options.add_argument('--allow-running-insecure-content')
            chrome_options.add_argument('--disable-features=VizDisplayCompositor')
            chrome_options.add_argument('--disable-plugins')
            chrome_options.add_argument('--disable-plugins-discovery')
            chrome_options.add_argument('--disable-flash')
            
            # 🔇 媒体策略设置 - 确保静音
            prefs = {
                "profile.default_content_setting_values.media_stream": 2,
                "profile.default_content_settings.popups": 0,
                "profile.managed_default_content_settings.images": 2,  # 不加载图片，节省带宽
                "profile.default_content_setting_values.notifications": 2
            }
            chrome_options.add_experimental_option("prefs", prefs)
            
            # 建立 WebDriver
            service = Service(ChromeDriverManager().install())
            driver = webdriver.Chrome(service=service, options=chrome_options)
            
            # 設定更寬鬆的超時
            driver.set_page_load_timeout(20)  # 優化頁面載入超時：45→25秒
            driver.implicitly_wait(10)  # 優化隱式等待：15→10秒
            
            self.created_count += 1
            print(f"🚗 創建 WebDriver 實例 #{self.created_count}")
            print(f"🆕 創建新 WebDriver，總數: {self.created_count}/{self.max_instances}")
            
            return driver
            
        except Exception as e:
            print(f"❌ 創建 WebDriver 失敗: {e}")
            raise
    
    @contextmanager
    def get_driver(self, proxy=None, thread_id=None):
        """
        獲取 WebDriver 實例 (上下文管理器) - 增强代理轮换功能
        
        使用方式:
            with pool.get_driver() as driver:
                driver.get("https://example.com")
                
        参数:
            proxy: 代理地址，如果提供则使用该代理
            thread_id: 线程ID，用于代理轮换
        """
        driver = None
        try:
            # 嘗試從池中獲取
            try:
                driver = self.pool.get_nowait()
                print("♻️  從池中獲取 WebDriver")
            except Empty:
                # 池為空，檢查是否可以創建新實例
                with self.lock:
                    current_active = len(self.active_drivers)
                    print(f"🔍 當前活躍驅動數: {current_active}/{self.max_instances}")

                    if current_active < self.max_instances:
                        # 🚨 增强：如果指定了线程ID，尝试获取新的代理
                        if thread_id is not None:
                            try:
                                # 导入代理管理器
                                import sys
                                import os
                                sys.path.append(os.path.join(os.path.dirname(__file__), '..'))
                                from proxy_manager import get_proxy_for_selenium, check_proxy_health
                                
                                # 检查代理池健康状态
                                if check_proxy_health():
                                    new_proxy = get_proxy_for_selenium()
                                    if new_proxy:
                                        proxy = new_proxy
                                        print(f"🌐 线程 {thread_id} 使用新代理: {proxy}")
                                    else:
                                        print(f"⚠️ 线程 {thread_id} 无法获取新代理，使用默认设置")
                                else:
                                    print(f"⚠️ 线程 {thread_id} 代理池不健康，使用默认设置")
                            except Exception as e:
                                print(f"⚠️ 线程 {thread_id} 代理获取失败: {e}")
                        
                        driver = self._create_driver(proxy)
                        print(f"🆕 創建新 WebDriver，總數: {current_active + 1}/{self.max_instances}")
                    else:
                        # 等待可用實例，適當延長等待時間以支持更長的處理時間
                        print("⏳ 等待可用的 WebDriver...")
                        try:
                            driver = self.pool.get(timeout=10)  # 增加超時時間：5→10秒
                            # 檢查獲取的WebDriver是否健康
                            if not self._is_driver_healthy(driver):
                                print("🏥 檢測到不健康的WebDriver，重新創建...")
                                try:
                                    driver.quit()
                                except:
                                    pass
                                driver = self._create_driver(proxy)
                        except Empty:
                            # 如果等待超時，強制清理並重新創建
                            print("⚠️ 等待超時，強制清理WebDriver池...")
                            self._force_cleanup()
                            driver = self._create_driver(proxy)
            
            # 記錄活躍驅動
            with self.lock:
                self.active_drivers.add(driver)
            
            yield driver
            
        except Exception as e:
            print(f"❌ WebDriver 使用時出錯: {e}")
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
                    # 檢查驅動是否仍然可用 - 使用健康檢查方法
                    if self._is_driver_healthy(driver):
                        self.pool.put_nowait(driver)
                        print("🔄 WebDriver 歸還到池中")
                    else:
                        # 驅動不健康，關閉它
                        try:
                            driver.quit()
                            print("🗑️  不健康的 WebDriver 已關閉")
                        except:
                            pass
                except:
                    # 驅動已損壞，關閉它
                    try:
                        driver.quit()
                        print("🗑️  損壞的 WebDriver 已關閉")
                    except:
                        pass
    
    def _force_cleanup(self):
        """強制清理所有WebDriver實例"""
        print("🧹 強制清理 WebDriver 池...")

        # 清理池中的實例
        while not self.pool.empty():
            try:
                driver = self.pool.get_nowait()
                driver.quit()
            except:
                pass

        # 清理活躍實例
        with self.lock:
            for driver in list(self.active_drivers):
                try:
                    driver.quit()
                except:
                    pass
            self.active_drivers.clear()

        print("✅ 強制清理完成，重置WebDriver池")

    def _is_driver_healthy(self, driver):
        """檢查WebDriver是否健康可用"""
        try:
            # 檢查session是否有效
            session_id = driver.session_id
            if not session_id:
                return False
            
            # 嘗試獲取當前URL（輕量級操作）
            driver.current_url
            
            # 檢查驅動是否響應（設置很短的超時）
            original_timeout = driver.timeouts.page_load
            driver.set_page_load_timeout(3)  # 3秒快速檢查
            
            # 恢復原始超時
            driver.set_page_load_timeout(original_timeout if original_timeout else 30)
            
            return True
        except Exception as e:
            print(f"🏥 WebDriver健康檢查失敗: {e}")
            return False

    def close_all(self):
        """關閉所有 WebDriver 實例"""
        print("🛑 關閉所有 WebDriver 實例...")

        # 關閉池中的實例
        while not self.pool.empty():
            try:
                driver = self.pool.get_nowait()
                driver.quit()
            except:
                pass

        # 關閉活躍的實例
        with self.lock:
            for driver in list(self.active_drivers):
                try:
                    driver.quit()
                except:
                    pass

            self.active_drivers.clear()
            self.created_count = 0
    
    def release_all_drivers(self):
        """釋放所有活躍的 WebDriver 資源，但保留池本身"""
        print("🧹 釋放所有活躍的 WebDriver 資源...")
        
        # 關閉活躍的實例
        active_count = 0
        with self.lock:
            active_count = len(self.active_drivers)
            for driver in list(self.active_drivers):
                try:
                    driver.quit()
                except:
                    pass
            
            self.active_drivers.clear()
        
        print(f"🧹 已釋放 {active_count} 個活躍的 WebDriver 實例")
        
        # 清空池並創建新的空池
        while not self.pool.empty():
            try:
                driver = self.pool.get_nowait()
                driver.quit()
            except:
                pass
        
        # 注意：活躍驅動已在上面清理，無需再次清理
        
        # 最終清理
        self.cleanup_zombie_processes()
        print("✅ 所有 WebDriver 實例已關閉")
        
        return {"released_drivers": active_count, "pool_status": self.get_status()}
    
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

def get_global_pool(max_instances=5, headless=True):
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
    
    print("🧪 測試 WebDriver 池...")
    
    # 創建池
    pool = WebDriverPool(max_instances=6, headless=True)
    
    # 測試獲取和歸還
    def test_worker(worker_id):
        with pool.get_driver() as driver:
            print(f"Worker {worker_id}: 獲取到 WebDriver")
            driver.get("https://www.google.com")
            print(f"Worker {worker_id}: 頁面標題 = {driver.title}")
            time.sleep(2)
            print(f"Worker {worker_id}: 完成")
    
    # 並行測試
    import threading
    threads = []
    for i in range(5):
        t = threading.Thread(target=test_worker, args=(i,))
        threads.append(t)
        t.start()
    
    for t in threads:
        t.join()
    
    print(f"池狀態: {pool.get_status()}")
    pool.close_all()
    print("測試完成")
