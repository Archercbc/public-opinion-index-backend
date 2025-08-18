#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube專用代理系統 - 整合版
整合代理抓取、管理、健康檢查和自動更新功能
"""

import os
import json
import time
import threading
import requests
import random
import logging
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
import schedule

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('proxy_system.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class YouTubeProxySystem:
    """YouTube專用代理系統 - 整合版"""
    
    def __init__(self, proxy_file='youtube_proxy_pool.json', max_proxies=100):
        self.proxy_file = proxy_file
        self.max_proxies = max_proxies
        self.proxy_pool = []
        self.lock = threading.Lock()
        self.health_check_interval = 300  # 5分鐘檢查一次
        self.auto_update_interval = 3600   # 1小時更新一次
        self.running = False
        
        # 載入現有代理池
        self.load_proxy_pool()
        
        # 如果代理池為空，立即抓取代理
        if not self.proxy_pool:
            logger.info("📁 代理池為空，立即抓取代理...")
            try:
                self.update_proxy_pool(force=True)
            except Exception as e:
                logger.error(f"❌ 初始代理抓取失敗: {e}")
        
        # 啟動自動更新線程
        self.start_auto_update()
    
    def load_proxy_pool(self):
        """載入代理池"""
        try:
            if os.path.exists(self.proxy_file):
                with open(self.proxy_file, 'r', encoding='utf-8') as f:
                    self.proxy_pool = json.load(f)
                logger.info(f"✅ 載入代理池: {len(self.proxy_pool)} 個代理")
            else:
                logger.info("📁 代理池檔案不存在，將創建新的代理池")
        except Exception as e:
            logger.error(f"❌ 載入代理池失敗: {e}")
            self.proxy_pool = []
    
    def save_proxy_pool(self):
        """保存代理池"""
        try:
            with open(self.proxy_file, 'w', encoding='utf-8') as f:
                json.dump(self.proxy_pool, f, ensure_ascii=False, indent=2)
            logger.info(f"💾 代理池已保存: {len(self.proxy_pool)} 個代理")
        except Exception as e:
            logger.error(f"❌ 保存代理池失敗: {e}")
    
    def scrape_proxies(self):
        """抓取代理IP - 整合多個來源"""
        logger.info("🔍 開始抓取代理IP...")
        all_proxies = []
        
        # 1. free-proxy-list.net
        try:
            proxies = self._scrape_free_proxy_list()
            all_proxies.extend(proxies)
            logger.info(f"✅ free-proxy-list: 抓取到 {len(proxies)} 個代理")
        except Exception as e:
            logger.error(f"❌ free-proxy-list 抓取失敗: {e}")
        
        # 2. proxyscrape.com
        try:
            proxies = self._scrape_proxyscrape()
            all_proxies.extend(proxies)
            logger.info(f"✅ proxyscrape: 抓取到 {len(proxies)} 個代理")
        except Exception as e:
            logger.error(f"❌ proxyscrape 抓取失敗: {e}")
        
        # 3. proxy-list.download
        try:
            proxies = self._scrape_proxy_list()
            all_proxies.extend(proxies)
            logger.info(f"✅ proxy-list: 抓取到 {len(proxies)} 個代理")
        except Exception as e:
            logger.error(f"❌ proxy-list 抓取失敗: {e}")
        
        # 4. geonode.com (付費API，免費版有限制)
        try:
            proxies = self._scrape_geonode()
            all_proxies.extend(proxies)
            logger.info(f"✅ geonode: 抓取到 {len(proxies)} 個代理")
        except Exception as e:
            logger.error(f"❌ geonode 抓取失敗: {e}")
        
        # 去重
        unique_proxies = self._deduplicate_proxies(all_proxies)
        logger.info(f"🔄 去重後代理數量: {len(unique_proxies)}")
        
        return unique_proxies
    
    def _scrape_free_proxy_list(self):
        """抓取 free-proxy-list.net"""
        proxies = []
        try:
            url = "https://free-proxy-list.net/"
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            
            # 解析HTML表格
            import re
            pattern = r'(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}):(\d+)'
            matches = re.findall(pattern, response.text)
            
            for ip, port in matches:
                proxies.append({
                    'ip': ip,
                    'port': port,
                    'protocol': 'http',
                    'source': 'free-proxy-list'
                })
                
        except Exception as e:
            logger.error(f"free-proxy-list 抓取失敗: {e}")
        
        return proxies
    
    def _scrape_proxyscrape(self):
        """抓取 proxyscrape.com"""
        proxies = []
        try:
            url = "https://api.proxyscrape.com/v2/?request=get&protocol=http&timeout=10000&country=all&ssl=all&anonymity=all"
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            
            lines = response.text.strip().split('\n')
            for line in lines:
                if ':' in line:
                    ip, port = line.split(':', 1)
                    proxies.append({
                        'ip': ip.strip(),
                        'port': port.strip(),
                        'protocol': 'http',
                        'source': 'proxyscrape'
                    })
                    
        except Exception as e:
            logger.error(f"proxyscrape 抓取失敗: {e}")
        
        return proxies
    
    def _scrape_proxy_list(self):
        """抓取 proxy-list.download"""
        proxies = []
        try:
            url = "https://www.proxy-list.download/api/v1/get?type=http"
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            
            lines = response.text.strip().split('\n')
            for line in lines:
                if ':' in line:
                    ip, port = line.split(':', 1)
                    proxies.append({
                        'ip': ip.strip(),
                        'port': port.strip(),
                        'protocol': 'http',
                        'source': 'proxy-list'
                    })
                    
        except Exception as e:
            logger.error(f"proxy-list 抓取失敗: {e}")
        
        return proxies
    
    def _scrape_geonode(self):
        """抓取 geonode.com (免費版有限制)"""
        proxies = []
        try:
            url = "https://proxylist.geonode.com/api/proxy-list?limit=100&page=1&sort_by=lastChecked&sort_type=desc&protocols=http%2Chttps"
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            
            data = response.json()
            if 'data' in data:
                for item in data['data']:
                    proxies.append({
                        'ip': item.get('ip', ''),
                        'port': item.get('port', ''),
                        'protocol': item.get('protocols', ['http'])[0],
                        'source': 'geonode',
                        'speed': item.get('speed', 0),
                        'uptime': item.get('uptime', 0)
                    })
                    
        except Exception as e:
            logger.error(f"geonode 抓取失敗: {e}")
        
        return proxies
    
    def _deduplicate_proxies(self, proxies):
        """去重代理"""
        unique_proxies = []
        seen = set()
        
        for proxy in proxies:
            key = f"{proxy['ip']}:{proxy['port']}"
            if key not in seen:
                seen.add(key)
                unique_proxies.append(proxy)
        
        return unique_proxies
    
    def health_check_proxy(self, proxy):
        """檢查單個代理健康狀態"""
        try:
            test_url = "https://httpbin.org/ip"
            timeout = 10
            
            proxies = {
                'http': f"{proxy['protocol']}://{proxy['ip']}:{proxy['port']}",
                'https': f"{proxy['protocol']}://{proxy['ip']}:{proxy['port']}"
            }
            
            start_time = time.time()
            response = requests.get(test_url, proxies=proxies, timeout=timeout)
            response_time = time.time() - start_time
            
            if response.status_code == 200:
                proxy['last_check'] = datetime.now().isoformat()
                proxy['response_time'] = round(response_time, 2)
                proxy['status'] = 'healthy'
                proxy['fail_count'] = 0
                return True, proxy
            else:
                return False, proxy
                
        except Exception as e:
            proxy['last_check'] = datetime.now().isoformat()
            proxy['status'] = 'unhealthy'
            proxy['fail_count'] = proxy.get('fail_count', 0) + 1
            return False, proxy
    
    def health_check_all(self):
        """檢查所有代理健康狀態"""
        logger.info("🏥 開始健康檢查...")
        
        with self.lock:
            if not self.proxy_pool:
                logger.warning("⚠️ 代理池為空，跳過健康檢查")
                return
            
            # 多線程健康檢查
            with ThreadPoolExecutor(max_workers=10) as executor:
                futures = []
                for proxy in self.proxy_pool:
                    future = executor.submit(self.health_check_proxy, proxy)
                    futures.append(future)
                
                healthy_count = 0
                for future in as_completed(futures):
                    try:
                        is_healthy, updated_proxy = future.result()
                        if is_healthy:
                            healthy_count += 1
                    except Exception as e:
                        logger.error(f"健康檢查失敗: {e}")
            
            # 移除不健康的代理
            self.proxy_pool = [p for p in self.proxy_pool if p.get('status') == 'healthy']
            
            logger.info(f"✅ 健康檢查完成: {healthy_count} 個健康代理")
            self.save_proxy_pool()
    
    def get_youtube_proxy(self):
        """獲取YouTube代理"""
        with self.lock:
            if not self.proxy_pool:
                logger.warning("⚠️ 代理池為空，嘗試更新...")
                self.update_proxy_pool()
                if not self.proxy_pool:
                    return None
            
            # 選擇響應時間最短的健康代理
            healthy_proxies = [p for p in self.proxy_pool if p.get('status') == 'healthy']
            if not healthy_proxies:
                logger.warning("⚠️ 沒有健康代理，嘗試更新...")
                self.update_proxy_pool()
                healthy_proxies = [p for p in self.proxy_pool if p.get('status') == 'healthy']
                if not healthy_proxies:
                    return None
            
            # 按響應時間排序，選擇最快的
            healthy_proxies.sort(key=lambda x: x.get('response_time', float('inf')))
            selected_proxy = healthy_proxies[0]
            
            logger.info(f"🌐 選擇代理: {selected_proxy['ip']}:{selected_proxy['port']} (響應時間: {selected_proxy.get('response_time', 'N/A')}s)")
            return selected_proxy
    
    def mark_proxy_failed(self, proxy):
        """標記代理失敗"""
        with self.lock:
            for p in self.proxy_pool:
                if p['ip'] == proxy['ip'] and p['port'] == proxy['port']:
                    p['fail_count'] = p.get('fail_count', 0) + 1
                    p['last_fail'] = datetime.now().isoformat()
                    
                    # 如果失敗次數過多，標記為不健康
                    if p['fail_count'] >= 3:
                        p['status'] = 'unhealthy'
                        logger.warning(f"⚠️ 代理 {p['ip']}:{p['port']} 失敗次數過多，標記為不健康")
                    
                    break
            
            self.save_proxy_pool()
    
    def mark_proxy_success(self, proxy):
        """標記代理成功"""
        with self.lock:
            for p in self.proxy_pool:
                if p['ip'] == proxy['ip'] and p['port'] == proxy['port']:
                    p['success_count'] = p.get('success_count', 0) + 1
                    p['last_success'] = datetime.now().isoformat()
                    p['fail_count'] = 0  # 重置失敗計數
                    break
            
            self.save_proxy_pool()
    
    def add_proxy(self, ip, port, protocol='http', source='manual'):
        """手動添加代理"""
        with self.lock:
            # 檢查是否已存在
            for p in self.proxy_pool:
                if p['ip'] == ip and p['port'] == port:
                    logger.info(f"ℹ️ 代理 {ip}:{port} 已存在")
                    return False
            
            new_proxy = {
                'ip': ip,
                'port': port,
                'protocol': protocol,
                'source': source,
                'status': 'unknown',
                'last_check': datetime.now().isoformat(),
                'fail_count': 0,
                'success_count': 0
            }
            
            self.proxy_pool.append(new_proxy)
            logger.info(f"✅ 添加代理: {ip}:{port}")
            self.save_proxy_pool()
            return True
    
    def remove_proxy(self, ip, port):
        """移除代理"""
        with self.lock:
            self.proxy_pool = [p for p in self.proxy_pool if not (p['ip'] == ip and p['port'] == port)]
            logger.info(f"🗑️ 移除代理: {ip}:{port}")
            self.save_proxy_pool()
    
    def update_proxy_pool(self, force=False):
        """更新代理池"""
        logger.info("🔄 開始更新代理池...")
        
        # 抓取新代理
        new_proxies = self.scrape_proxies()
        
        if not new_proxies:
            logger.warning("⚠️ 沒有抓取到新代理")
            return False
        
        # 健康檢查新代理
        logger.info("🏥 檢查新代理健康狀態...")
        healthy_new_proxies = []
        
        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = []
            for proxy in new_proxies:
                future = executor.submit(self.health_check_proxy, proxy)
                futures.append(future)
            
            for future in as_completed(futures):
                try:
                    is_healthy, updated_proxy = future.result()
                    if is_healthy:
                        healthy_new_proxies.append(updated_proxy)
                except Exception as e:
                    logger.error(f"新代理健康檢查失敗: {e}")
        
        if not healthy_new_proxies:
            logger.warning("⚠️ 沒有健康的新代理")
            return False
        
        # 合併到現有代理池
        with self.lock:
            # 添加新代理
            for new_proxy in healthy_new_proxies:
                # 檢查是否已存在
                exists = False
                for existing_proxy in self.proxy_pool:
                    if existing_proxy['ip'] == new_proxy['ip'] and existing_proxy['port'] == new_proxy['port']:
                        exists = True
                        break
                
                if not exists:
                    self.proxy_pool.append(new_proxy)
            
            # 限制代理數量
            if len(self.proxy_pool) > self.max_proxies:
                # 按響應時間和成功率排序，保留最好的
                self.proxy_pool.sort(key=lambda x: (
                    x.get('fail_count', 0),
                    -x.get('success_count', 0),
                    x.get('response_time', float('inf'))
                ))
                self.proxy_pool = self.proxy_pool[:self.max_proxies]
            
            logger.info(f"✅ 代理池更新完成: {len(self.proxy_pool)} 個代理")
            self.save_proxy_pool()
        
        return True
    
    def get_proxy_stats(self):
        """獲取代理統計信息"""
        with self.lock:
            total = len(self.proxy_pool)
            healthy = len([p for p in self.proxy_pool if p.get('status') == 'healthy'])
            unhealthy = len([p for p in self.proxy_pool if p.get('status') == 'unhealthy'])
            unknown = len([p for p in self.proxy_pool if p.get('status') == 'unknown'])
            
            # 計算平均響應時間
            response_times = [p.get('response_time', 0) for p in self.proxy_pool if p.get('response_time')]
            avg_response_time = sum(response_times) / len(response_times) if response_times else 0
            
            return {
                'total': total,
                'healthy': healthy,
                'unhealthy': unhealthy,
                'unknown': unknown,
                'avg_response_time': round(avg_response_time, 2),
                'last_update': datetime.now().isoformat()
            }
    
    def start_auto_update(self):
        """啟動自動更新"""
        if self.running:
            return
        
        self.running = True
        
        def auto_update_worker():
            while self.running:
                try:
                    # 每小時更新一次代理池
                    schedule.run_pending()
                    time.sleep(60)  # 每分鐘檢查一次
                except Exception as e:
                    logger.error(f"自動更新線程錯誤: {e}")
                    time.sleep(60)
        
        # 設置定時任務
        schedule.every(self.auto_update_interval).seconds.do(self.update_proxy_pool)
        schedule.every(self.health_check_interval).seconds.do(self.health_check_all)
        
        # 啟動線程
        update_thread = threading.Thread(target=auto_update_worker, daemon=True)
        update_thread.start()
        
        logger.info("🚀 自動更新線程已啟動")
    
    def stop_auto_update(self):
        """停止自動更新"""
        self.running = False
        logger.info("⏹️ 自動更新線程已停止")
    
    def get_all_proxies(self):
        """獲取所有代理"""
        with self.lock:
            return self.proxy_pool.copy()
    
    def clear_proxy_pool(self):
        """清空代理池"""
        with self.lock:
            self.proxy_pool.clear()
            self.save_proxy_pool()
            logger.info("🗑️ 代理池已清空")

# 全局代理系統實例
_proxy_system = None

def get_proxy_system():
    """獲取代理系統實例"""
    global _proxy_system
    if _proxy_system is None:
        _proxy_system = YouTubeProxySystem()
    return _proxy_system

# 兼容性函數
def get_youtube_proxy():
    """獲取YouTube代理（兼容性函數）"""
    return get_proxy_system().get_youtube_proxy()

def mark_proxy_failed(proxy):
    """標記代理失敗（兼容性函數）"""
    get_proxy_system().mark_proxy_failed(proxy)

def mark_proxy_success(proxy):
    """標記代理成功（兼容性函數）"""
    get_proxy_system().mark_proxy_success(proxy)

def get_proxy_stats():
    """獲取代理統計（兼容性函數）"""
    return get_proxy_system().get_proxy_stats()

def update_proxy_pool(force=False):
    """更新代理池（兼容性函數）"""
    return get_proxy_system().update_proxy_pool(force)

def health_check_all():
    """健康檢查所有代理（兼容性函數）"""
    get_proxy_system().health_check_all()

if __name__ == "__main__":
    # 測試代理系統
    print("🧪 測試YouTube代理系統...")
    
    proxy_system = YouTubeProxySystem()
    
    # 更新代理池
    print("🔄 更新代理池...")
    success = proxy_system.update_proxy_pool()
    print(f"更新結果: {'成功' if success else '失敗'}")
    
    # 獲取統計信息
    stats = proxy_system.get_proxy_stats()
    print(f"代理統計: {stats}")
    
    # 獲取代理
    proxy = proxy_system.get_youtube_proxy()
    if proxy:
        print(f"選擇的代理: {proxy['ip']}:{proxy['port']}")
    else:
        print("沒有可用代理")
    
    # 等待一段時間讓自動更新運行
    print("⏳ 等待30秒讓自動更新運行...")
    time.sleep(30)
    
    # 再次獲取統計信息
    stats = proxy_system.get_proxy_stats()
    print(f"更新後的代理統計: {stats}")
    
    # 停止自動更新
    proxy_system.stop_auto_update()
    print("✅ 測試完成")
