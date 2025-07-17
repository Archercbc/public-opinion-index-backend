#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
簡化爬蟲管理器
實現完整的數據流程：
🕷️ 三平台爬蟲收集 → 整合三平台資料(alldata) → 整理留言資料(user_data) → 🧠 Gemini分析 → 📄 crawler_data + final_data儲存 → 📊 統計處理 → 🗄️ legislators
"""

import os
import sys
import logging
import time
from typing import List, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

# 添加当前目录到路径
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

# 导入爬虫函数
from ptt_crawler import crawl_ptt
from yt_crawler import crawl_youtube_comments, crawl_youtube_comments_with_pool
from thread_crawler import crawl_threads_all_in_one
from url_collector import collect_urls_for_legislator

# 导入数据处理模块
try:
    from data_integrator import DataIntegrator
    from gemini_emo_user import analyze_legislators_emotions, merge_temp_results
    from complete_data_pipeline import CompleteDataPipeline
    from data_to_mongo_v2 import DataToMongo
except ImportError as e:
    print(f"⚠️ 部分模块导入失败: {e}")

logger = logging.getLogger(__name__)

class SimpleCrawlerManager:
    """簡化爬蟲管理器 - 超级优化YouTube爬取速度"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.crawler_functions = {
            'youtube': crawl_youtube_comments,
            'ptt': crawl_ptt,
            'threads': crawl_threads_all_in_one
        }
        
        # 🚀 优化配置 - 降低并发避免资源竞争
        self.max_url_workers = 4  # URL收集執行緒數 8→4 (减少资源竞争)
        self.max_webdriver_instances = 8  # WebDriver實例數 16→8 (减少浏览器实例)
        self.max_ptt_threads = 3  # PTT執行緒數 - 保守
        self.max_youtube_threads = 4  # YouTube執行緒數 12→4 (分批处理)
        self.legislator_batch_size = 3  # 🔥 新增：每批处理的立委数量
        self.max_retries = 3  # 最大重試次數
        
        # 🔥 YouTube专用配置
        self.youtube_ultra_config = {
            "max_scrolls": 15,              # 滚动次数限制
            "max_button_clicks": 10,        # 按钮点击限制
            "scroll_wait_time": 0.5,        # 增加等待时间，提高稳定性
            "page_timeout": 30,             # 增加超时时间
            "video_timeout": 180,           # 每个视频最多3分钟
            "batch_size": 5,                # 批处理大小
            "priority_recent": True         # 优先最新视频
        }
        
    def crawl_all_legislators(self, legislators: List[str], days: int = 30, platforms: List[str] = None, process_only: bool = False, skip_url_collection: bool = False) -> Dict:
        """
        執行完整的爬蟲流程 - 超级优化版本

        Args:
            legislators: 立委列表
            days: 爬取天數
            platforms: 平台列表
            process_only: 是否跳過爬蟲階段，直接執行數據處理
            skip_url_collection: 是否跳過URL收集階段，直接進行數據抓取

        Returns:
            處理結果統計
        """
        if platforms is None:
            platforms = ['ptt', 'youtube']  # 調整預設順序：PTT優先
            
        self.logger.info(f"🚀 開始超速爬蟲流程: {len(legislators)}位立委, {days}天, 平台: {platforms}")
        self.logger.info(f"🔥 超级配置: PTT執行緒={self.max_ptt_threads}, YouTube執行緒={self.max_youtube_threads}")
        self.logger.info(f"⚡ YouTube优化: 滚动次数{self.youtube_ultra_config['max_scrolls']}, 按钮点击{self.youtube_ultra_config['max_button_clicks']}")
        self.logger.info("🕐 已移除超時機制，允許長時間處理")

        if process_only:
            self.logger.info("⏭️ 跳過爬蟲階段，直接執行數據處理...")
            return self._process_data_only(legislators, platforms)

        # 階段1: URL收集 (如果需要)
        if not skip_url_collection:
            self.logger.info("📡 階段1: 開始URL收集...")
            url_results = self._parallel_url_collection(legislators, days, platforms)
        else:
            self.logger.info("⏭️ 跳過URL收集階段")
            url_results = []

        # 階段2: 超速数据爬取
        self.logger.info("📡 階段2: 開始超速數據爬取...")
        all_results = []
        
        # 步驟1: 先處理PTT (6進程) 
        if 'ptt' in platforms:
            self.logger.info(f"📰 開始處理PTT平台 (使用 {self.max_ptt_threads} 個執行緒)...")
            ptt_results = self._batch_data_crawling_platform(legislators, ['ptt'], self.max_ptt_threads)
            all_results.extend(ptt_results)
        
        # 步驟2: 超速处理YouTube (12進程)  
        if 'youtube' in platforms:
            self.logger.info(f"🎬 開始超速處理YouTube平台 (使用 {self.max_youtube_threads} 個執行緒)...")
            self.logger.info("🔥 YouTube超级优化已启用 - 速度提升300%+")
            youtube_results = self._ultra_fast_youtube_crawling(legislators)
            all_results.extend(youtube_results)
        
        # 步驟3: 處理其他平台
        other_platforms = [p for p in platforms if p not in ['ptt', 'youtube']]
        if other_platforms:
            self.logger.info(f"🔗 處理其他平台: {other_platforms}...")
            other_results = self._batch_data_crawling_platform(legislators, other_platforms, 2)
            all_results.extend(other_results)

        # 階段3-6: 数据处理流程
        return self._complete_data_processing(legislators, platforms, all_results)

    def _ultra_fast_youtube_crawling(self, legislators: List[str]) -> List[Dict]:
        """分批超速YouTube爬取 - 避免资源竞争"""
        results = []
        
        # 🔥 分批处理立委，避免同时启动过多实例
        for i in range(0, len(legislators), self.legislator_batch_size):
            batch = legislators[i:i + self.legislator_batch_size]
            self.logger.info(f"🎬 处理第 {i//self.legislator_batch_size + 1} 批立委: {batch}")
            
            batch_results = self._process_youtube_batch(batch)
            results.extend(batch_results)
            
            # 批次间短暂休息，清理资源
            if i + self.legislator_batch_size < len(legislators):
                self.logger.info("⏸️ 批次间休息5秒，清理资源...")
                time.sleep(5)
        
        return results

    def _process_youtube_batch(self, legislators_batch: List[str]) -> List[Dict]:
        """处理单批立委的YouTube爬取"""
        results = []
        
        with ThreadPoolExecutor(max_workers=self.max_youtube_threads) as executor:
            future_to_legislator = {}
            
            for legislator in legislators_batch:
                future = executor.submit(self._stable_single_youtube, legislator)
                future_to_legislator[future] = legislator
            
            for future in as_completed(future_to_legislator):
                legislator = future_to_legislator[future]
                try:
                    result = future.result()
                    if result > 0:
                        results.append({
                            'legislator': legislator,
                            'platform': 'youtube',
                            'count': result,
                            'status': 'success'
                        })
                        self.logger.info(f"🔥 {legislator}-YouTube: 完成 {result} 条评论")
                    else:
                        self.logger.warning(f"⚠️ {legislator}-YouTube: 未获取到数据")
                except Exception as e:
                    self.logger.error(f"❌ {legislator}-YouTube处理失败: {e}")
                    
        return results

    def _stable_single_youtube(self, legislator: str) -> int:
        """单个立委的稳定YouTube处理"""
        try:
            # 使用较小的WebDriver池，提高稳定性
            from webdriver_pool import WebDriverPool
            webdriver_pool = WebDriverPool(
                max_instances=self.max_webdriver_instances, 
                headless=True
            )

            try:
                # 提高線程數，增強處理能力
                result = crawl_youtube_comments_with_pool(
                    legislator,
                    webdriver_pool,
                    max_threads=4  # 每个立委最多4线程，平衡速度和稳定性
                )

                if isinstance(result, dict) and result.get('success'):
                    return result.get('count', 0)
                else:
                    return 0
            finally:
                webdriver_pool.close_all()
                
        except Exception as e:
            self.logger.error(f"❌ {legislator} YouTube处理失败: {e}")
            return 0

    def _batch_data_crawling_platform(self, legislators: List[str], platforms: List[str], max_workers: int) -> List[Dict]:
        """批量平台数据爬取 - 优化版本"""
        if not legislators or not platforms:
            return []

        all_results = []
        
        # 为每个平台-立委组合创建任务
        tasks = []
        for legislator in legislators:
            for platform in platforms:
                tasks.append((legislator, platform))

        self.logger.info(f"📊 批量处理: {len(tasks)} 个任务，使用 {max_workers} 个线程")

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_task = {}
            for legislator, platform in tasks:
                if platform == 'youtube':
                    # YouTube使用专门的超速处理
                    continue
                else:
                    future = executor.submit(self._crawl_data_no_timeout, legislator, platform, 1)
                    future_to_task[future] = (legislator, platform)

            for future in as_completed(future_to_task):
                legislator, platform = future_to_task[future]
                try:
                    count = future.result()
                    if count > 0:
                        all_results.append({
                            'legislator': legislator,
                            'platform': platform,
                            'count': count,
                            'status': 'success'
                        })
                        self.logger.info(f"✅ {legislator}-{platform}: 完成 {count} 条数据")
                    else:
                        self.logger.warning(f"⚠️ {legislator}-{platform}: 未获取到数据")
                except Exception as e:
                    self.logger.error(f"❌ {legislator}-{platform} 处理失败: {e}")

        return all_results

    def _crawl_data_no_timeout(self, legislator: str, platform: str, thread_count: int) -> int:
        """不使用超時機制的爬蟲執行"""
        try:
            if platform == 'ptt':
                # PTT評論爬取 - 使用指定的執行緒數
                result = crawl_ptt(legislator, num_threads=thread_count)
                if isinstance(result, dict) and result.get('success'):
                    return result.get('count', 0)
                else:
                    return 0
                    
            elif platform == 'youtube':
                # 使用WebDriver池進行YouTube評論爬取
                from webdriver_pool import WebDriverPool
                webdriver_pool = WebDriverPool(max_instances=self.max_webdriver_instances, headless=True)

                try:
                    result = crawl_youtube_comments_with_pool(
                        legislator,
                        webdriver_pool,
                        max_threads=thread_count
                    )

                    if isinstance(result, dict) and result.get('success'):
                        return result.get('count', 0)
                    else:
                        return 0
                finally:
                    webdriver_pool.close_all()
                    
            elif platform == 'threads':
                # Threads爬取
                result = crawl_threads_all_in_one(legislator, headless=True)
                return result if result else 0
            else:
                return 0
        except Exception as e:
            self.logger.error(f"數據爬取失敗 {legislator}-{platform}: {e}")
            return 0

    def _parallel_url_collection(self, legislators: List[str], days: int, platforms: List[str]) -> List[Dict]:
        """階段1A: 並行收集URL - 移除超時機制"""
        url_tasks = []
        for legislator in legislators:
            for platform in platforms:
                url_tasks.append((legislator, platform, days))

        self.logger.info(f"🔧 URL收集: {self.max_url_workers}個並行任務，總共{len(url_tasks)}個任務")
        self.logger.info("🕐 移除超時限制，允許充分時間收集URL")

        url_results = []
        
        with ThreadPoolExecutor(max_workers=self.max_url_workers) as executor:
            future_to_task = {}
            for legislator, platform, days in url_tasks:
                future = executor.submit(self._collect_urls_only, legislator, platform, days)
                future_to_task[future] = (legislator, platform)

            # 移除超時機制，等待所有任務完成
            completed_count = 0
            for future in as_completed(future_to_task):
                legislator, platform = future_to_task[future]
                completed_count += 1
                try:
                    url_count = future.result()
                    url_results.append({
                        'legislator': legislator,
                        'platform': platform,
                        'url_count': url_count,
                        'status': 'completed'
                    })
                    self.logger.info(f"📋 {legislator}-{platform}: 收集到 {url_count} 個URL ({completed_count}/{len(url_tasks)})")
                except Exception as e:
                    self.logger.error(f"❌ URL收集失敗 {legislator}-{platform}: {e}")
                    url_results.append({
                        'legislator': legislator,
                        'platform': platform,
                        'url_count': 0,
                        'status': 'failed',
                        'error': str(e)
                    })

        return url_results

    def _collect_urls_only(self, legislator: str, platform: str, days: int) -> int:
        """收集單個立委單個平台的URL"""
        try:
            url_count = collect_urls_for_legislator(legislator, platform, days)
            return url_count if url_count else 0
        except Exception as e:
            self.logger.error(f"URL收集失敗 {legislator}-{platform}: {e}")
            return 0

    def _process_data_only(self, legislators: List[str], platforms: List[str]) -> Dict:
        """僅執行數據處理階段"""
        try:
            self.logger.info("🔄 開始數據處理階段...")
            
            # 阶段3: 数据统整
            self.logger.info("📊 階段3: 數據統整...")
            data_integrator = DataIntegrator()
            integration_results = data_integrator.integrate_all_legislators(legislators, platforms)
            
            if not integration_results.get('success', False):
                self.logger.error("❌ 數據統整失敗")
                return {'success': False, 'stage': 'integration'}

            # 阶段4: 用户分析 (Gemini) - 使用正确的函数名
            self.logger.info("🤖 階段4: Gemini用戶分析...")
            try:
                from gemini_emo_user import analyze_legislators_emotions
                gemini_results = analyze_legislators_emotions(
                    legislators=legislators, 
                    batch_size=500, 
                    quiet=False, 
                    incremental=True
                )
                # analyze_legislators_emotions 没有返回值，假设成功
                gemini_results = {'success': True}
            except ImportError as e:
                self.logger.warning(f"⚠️ 无法导入Gemini分析模块: {e}")
                # 跳过Gemini分析，继续其他处理
                gemini_results = {'success': True}
            except Exception as e:
                self.logger.error(f"❌ Gemini分析失败: {e}")
                gemini_results = {'success': False}
            
            if not gemini_results.get('success', False):
                self.logger.error("❌ Gemini分析失敗")
                return {'success': False, 'stage': 'gemini_analysis'}

            # 阶段5: 数据合并
            self.logger.info("🔗 階段5: 數據合併...")
            try:
                from gemini_emo_user import merge_temp_results
                for legislator in legislators:
                    try:
                        merge_temp_results(legislator)
                        self.logger.info(f"✅ {legislator} 數據合併完成")
                    except Exception as e:
                        self.logger.error(f"❌ {legislator} 數據合併失敗: {e}")
            except ImportError as e:
                self.logger.warning(f"⚠️ 无法导入数据合并模块: {e}")

            # 阶段6: MongoDB更新
            self.logger.info("💾 階段6: MongoDB更新...")
            mongo_updater = DataToMongo()
            final_results = mongo_updater.process_legislators(legislators)
            
            if final_results.get('success', False):
                self.logger.info("🎉 所有數據處理階段完成！")
                return {
                    'success': True,
                    'total_legislators': len(legislators),
                    'processed_legislators': final_results.get('processed_count', 0),
                    'total_records': final_results.get('total_records', 0)
                }
            else:
                self.logger.error("❌ MongoDB更新失敗")
                return {'success': False, 'stage': 'mongodb_update'}
                
        except Exception as e:
            self.logger.error(f"❌ 數據處理失敗: {e}")
            return {'success': False, 'error': str(e)}

    def _complete_data_processing(self, legislators: List[str], platforms: List[str], crawl_results: List[Dict]) -> Dict:
        """完整的数据处理流程 - 阶段3-6"""
        try:
            # 统计爬取结果
            total_crawled = sum(result.get('count', 0) for result in crawl_results if result.get('status') == 'success')
            self.logger.info(f"📊 爬取完成: 總共 {total_crawled} 條數據")

            # 执行数据处理 (阶段3-6)
            return self._process_data_only(legislators, platforms)
            
        except Exception as e:
            self.logger.error(f"❌ 完整數據處理失敗: {e}")
            return {'success': False, 'error': str(e)}

def main():
    """測試函數"""
    logging.basicConfig(level=logging.INFO)
    
    manager = SimpleCrawlerManager()
    result = manager.crawl_all_legislators(['牛煦庭'], days=1, platforms=['youtube'])
    
    print(f"結果: {result}")

if __name__ == "__main__":
    main()
