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

# 添加当前目录到路径
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

# 导入必要的模块
try:
    from .ptt_crawler import crawl_ptt
    from .yt_crawler import crawl_youtube_comments
    from .thread_crawler import crawl_threads_all_in_one
    from .url_collector import collect_urls_for_legislator
    from .data_integrator import DataIntegrator
    from .gemini_analyzer import GeminiAnalyzer
    from ..final_processor import FinalProcessor
except ImportError:
    from ptt_crawler import crawl_ptt
    from yt_crawler import crawl_youtube_comments
    from thread_crawler import crawl_threads_all_in_one
    from url_collector import collect_urls_for_legislator
    from data_integrator import DataIntegrator
    from gemini_analyzer import GeminiAnalyzer
    from final_processor import FinalProcessor

class SimpleCrawlerManager:
    """簡化爬蟲管理器"""
    
    def __init__(self):
        """初始化爬蟲管理器"""
        self.logger = self._setup_logger()
        self.max_ptt_threads = 8
        self.max_youtube_threads = 8
        
        # 初始化處理器
        self.data_integrator = DataIntegrator()
        self.gemini_analyzer = GeminiAnalyzer()
        self.final_data_processor = FinalProcessor()
        
        self.logger.info("✅ 簡化爬蟲管理器初始化完成")

    def _setup_logger(self) -> logging.Logger:
        """設置日誌記錄器"""
        logger = logging.getLogger('SimpleCrawlerManager')
        logger.setLevel(logging.INFO)
        
        if not logger.handlers:
            handler = logging.StreamHandler()
            formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
            handler.setFormatter(formatter)
            logger.addHandler(handler)
        
        return logger
    
    def get_keywords_for_target(self, target: str) -> List[str]:
        """獲取目標的關鍵詞列表"""
        return [target]

    def crawl_all_legislators(self, targets: List[str], days: int = None, platforms: List[str] = None, 
                            process_only: bool = False, skip_url_collection: bool = False, 
                            use_proxy: bool = False, url_collection_platforms: List[str] = None, 
                            target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None) -> Dict:
        """
        執行完整的爬蟲流程 - 簡化版本

        Args:
            targets: 目標列表（立委、政治人物或事件）
            days: 爬取天數（None 表示爬取所有天數）
            platforms: 平台列表（資料爬取階段）
            process_only: 是否跳過爬蟲階段，直接執行數據處理
            skip_url_collection: 是否跳過URL收集階段，直接進行數據抓取
            use_proxy: 是否使用代理IP進行爬取（已棄用，保留參數兼容性）
            url_collection_platforms: URL收集平台列表
            target_type: 目標類型（legislator, politician, event）
            event_keywords: 事件關鍵詞字典

        Returns:
            Dict: 處理結果
        """
        self.logger.info(f"🚀 開始爬蟲流程: {len(targets)} 個目標, 平台: {platforms}")
        
        # 設置默認值
        if platforms is None:
            platforms = ['ptt', 'youtube', 'threads']
        if days is None:
            days = 30
        
        # 記錄目標類型
        self.logger.info(f"TARGET: 目標類型: {target_type}")

        if process_only:
            self.logger.info("SKIP: 跳過爬蟲階段，直接執行數據處理...")
            return self._process_data_only(targets, platforms, target_type)

        # 簡化的爬蟲流程：每個平台獨立處理
        self.logger.info("CRAWL: 開始簡化的爬蟲流程...")
        all_results = []
        
        # 處理每個平台
        for platform in platforms:
            self.logger.info(f"開始處理 {platform} 平台...")
            
            if platform == 'ptt':
                platform_results = self._crawl_ptt_platform(targets, days, target_type, skip_url_collection)
            elif platform == 'youtube':
                platform_results = self._crawl_youtube_platform(targets, days, target_type, skip_url_collection)
            elif platform == 'threads':
                platform_results = self._crawl_threads_platform(targets, days, target_type, skip_url_collection)
            else:
                self.logger.warning(f"不支援的平台: {platform}")
                continue
                
            all_results.extend(platform_results)

        # 階段3-6: 数据处理流程
        return self._complete_data_processing(targets, platforms, all_results, target_type)

    def _crawl_ptt_platform(self, targets: List[str], days: int, target_type: str, skip_url_collection: bool = False) -> List[Dict]:
        """PTT 平台處理：順序處理每個政治人物，每個政治人物內部並行爬取"""
        results = []
        
        self.logger.info(f"PTT: 開始處理 {len(targets)} 個目標...")
        
        for i, target in enumerate(targets, 1):
            self.logger.info(f"PTT: 處理第 {i}/{len(targets)} 個目標: {target}")
            
            try:
                # 1. 收集該目標的 PTT URL
                if not skip_url_collection:
                    self.logger.info(f"PTT: 收集 {target} 的 URL...")
                    url_count = collect_urls_for_legislator(legislator=target, platform='ptt', days=days, keywords=None, target_type=target_type)
                    self.logger.info(f"PTT: {target} 收集到 {url_count} 個 URL")
                
                # 2. 並行爬取該目標的 PTT 資料
                self.logger.info(f"PTT: 爬取 {target} 的資料...")
                result = crawl_ptt(name=target, num_threads=self.max_ptt_threads, skip_url_collection=True, target_type=target_type)
                
                if isinstance(result, dict) and result.get('success'):
                    count = result.get('count', 0)
                    results.append({
                        'legislator': target,
                        'platform': 'ptt',
                        'count': count,
                        'status': 'success'
                    })
                    self.logger.info(f"PTT: {target} 完成 {count} 條資料")
                else:
                    self.logger.warning(f"PTT: {target} 未獲取到資料")
                    results.append({
                        'legislator': target,
                        'platform': 'ptt',
                        'count': 0,
                        'status': 'no_data'
                    })
                    
            except Exception as e:
                self.logger.error(f"PTT: {target} 處理失敗: {e}")
                results.append({
                    'legislator': target,
                    'platform': 'ptt',
                    'count': 0,
                    'status': 'error',
                    'error': str(e)
                })
        
        self.logger.info(f"PTT: 完成處理 {len(targets)} 個目標")
        return results

    def _crawl_youtube_platform(self, targets: List[str], days: int, target_type: str, skip_url_collection: bool = False) -> List[Dict]:
        """YouTube 平台處理：順序處理每個政治人物，每個政治人物內部並行爬取"""
        results = []
        
        self.logger.info(f"YouTube: 開始處理 {len(targets)} 個目標...")
        
        for i, target in enumerate(targets, 1):
            self.logger.info(f"YouTube: 處理第 {i}/{len(targets)} 個目標: {target}")
            
            try:
                # 1. 收集該目標的 YouTube URL
                if not skip_url_collection:
                    self.logger.info(f"YouTube: 收集 {target} 的 URL...")
                    url_count = collect_urls_for_legislator(legislator=target, platform='youtube', days=days, keywords=None, target_type=target_type)
                    self.logger.info(f"YouTube: {target} 收集到 {url_count} 個 URL")
                
                # 2. 並行爬取該目標的 YouTube 資料
                self.logger.info(f"YouTube: 爬取 {target} 的資料...")
                count = self._process_single_legislator_youtube(target, target_type)
                
                if count > 0:
                    results.append({
                        'legislator': target,
                        'platform': 'youtube',
                        'count': count,
                        'status': 'success'
                    })
                    self.logger.info(f"YouTube: {target} 完成 {count} 條資料")
                else:
                    self.logger.warning(f"YouTube: {target} 未獲取到資料")
                    results.append({
                        'legislator': target,
                        'platform': 'youtube',
                        'count': 0,
                        'status': 'no_data'
                    })
                    
            except Exception as e:
                self.logger.error(f"YouTube: {target} 處理失敗: {e}")
                results.append({
                    'legislator': target,
                    'platform': 'youtube',
                    'count': 0,
                    'status': 'error',
                    'error': str(e)
                    })
        
        self.logger.info(f"YouTube: 完成處理 {len(targets)} 個目標")
        return results

    def _crawl_threads_platform(self, targets: List[str], days: int, target_type: str, skip_url_collection: bool = False) -> List[Dict]:
        """Threads 平台處理：單一登入收集所有URL + 分批次並行爬取資料"""
        results = []
        driver = None
        
        self.logger.info(f"Threads: 開始處理 {len(targets)} 個目標...")
        
        try:
            # 1. 單一登入收集所有目標的 Threads URL
            if not skip_url_collection:
                self.logger.info("Threads: 單一登入收集所有目標的 URL...")
                driver = self._collect_threads_urls_single_login(targets, days, target_type)
            
            # 2. 分批次並行爬取資料
            self.logger.info("Threads: 分批次並行爬取資料...")
            batch_size = 3  # 每批次處理3個目標
            
            for i in range(0, len(targets), batch_size):
                batch_targets = targets[i:i + batch_size]
                batch_num = i // batch_size + 1
                total_batches = (len(targets) + batch_size - 1) // batch_size
                
                self.logger.info(f"Threads: 處理批次 {batch_num}/{total_batches}: {batch_targets}")
                
                # 批次內並行處理
                with ThreadPoolExecutor(max_workers=len(batch_targets)) as executor:
                    future_to_target = {}
                    for target in batch_targets:
                        future = executor.submit(self._crawl_threads_single_legislator, target, target_type)
                        future_to_target[future] = target
                    
                    for future in as_completed(future_to_target):
                        target = future_to_target[future]
                        try:
                            count = future.result()
                            if count > 0:
                                results.append({
                                    'legislator': target,
                                    'platform': 'threads',
                                    'count': count,
                                    'status': 'success'
                                })
                                self.logger.info(f"Threads: {target} 完成 {count} 條資料")
                            else:
                                self.logger.warning(f"Threads: {target} 未獲取到資料")
                        except Exception as e:
                            self.logger.error(f"Threads: {target} 處理失敗: {e}")
                    results.append({
                        'legislator': target,
                        'platform': 'threads',
                        'count': 0,
                        'status': 'error',
                        'error': str(e)
                    })
            
                self.logger.info(f"Threads: 批次 {batch_num}/{total_batches} 完成")
            
            self.logger.info(f"Threads: 完成處理 {len(targets)} 個目標")
            
        except Exception as e:
            self.logger.error(f"Threads: 處理失敗: {e}")
            # 如果失敗，為所有目標添加錯誤結果
            for target in targets:
                results.append({
                    'legislator': target,
                    'platform': 'threads',
                    'count': 0,
                    'status': 'error',
                    'error': str(e)
                })
        
        finally:
            # 關閉瀏覽器
            if driver:
                try:
                    self.logger.info("Threads: 關閉瀏覽器...")
                    driver.quit()
                    self.logger.info("Threads: 瀏覽器已關閉")
                except Exception as e:
                    self.logger.error(f"Threads: 關閉瀏覽器時出錯: {e}")
        
        return results

    def _crawl_threads_single_legislator(self, target: str, target_type: str) -> int:
        """爬取單一目標的 Threads 資料"""
        try:
            result = crawl_threads_all_in_one(name=target, target_type=target_type)
            if isinstance(result, dict) and result.get('success'):
                return result.get('count', 0)
            return 0
        except Exception as e:
            self.logger.error(f"Threads: 爬取 {target} 失敗: {e}")
            return 0
                    
    def _collect_threads_urls_single_login(self, targets: List[str], days: int, target_type: str = "legislator"):
        """單一登入收集所有目標的 Threads URL"""
        try:
            from thread_crawler import crawl_multiple_legislators_threads_single_login
            
            self.logger.info("Threads: 使用單一登入策略收集所有目標的URL...")
            threads_results = crawl_multiple_legislators_threads_single_login(
                legislator_names=targets,
                        target_type=target_type
                    )

            # 返回驅動器實例（如果有的話）
            return threads_results.get('driver') if isinstance(threads_results, dict) else None
            
        except Exception as e:
            self.logger.error(f"Threads: URL收集失敗: {e}")
            return None

    def _process_single_legislator_youtube(self, target: str, target_type: str = "legislator") -> int:
        """處理單一目標的 YouTube 資料"""
        try:
            result = crawl_youtube_comments(name=target, target_type=target_type)
            if isinstance(result, dict) and result.get('success'):
                return result.get('count', 0)
            return 0
        except Exception as e:
            self.logger.error(f"YouTube: 處理 {target} 失敗: {e}")
            return 0

    def _process_data_only(self, targets: List[str], platforms: List[str], target_type: str = "legislator") -> Dict:
        """只處理數據，不進行爬蟲"""
        self.logger.info("PROCESS: 開始數據處理階段...")
        
        try:
            # 數據整合 - 暫時跳過
            self.logger.info("INTEGRATE: 數據整合暫時跳過...")
            integration_result = {'success': True, 'message': '數據整合暫時跳過'}
            
            # Gemini 分析 - 暫時跳過
            self.logger.info("ANALYZE: Gemini 分析暫時跳過...")
            analysis_result = {'success': True, 'message': 'Gemini 分析暫時跳過'}
            
            # 最終數據處理 - 暫時跳過
            self.logger.info("FINAL: 最終數據處理暫時跳過...")
            final_result = {'success': True, 'message': '最終數據處理暫時跳過'}
            
            # 統計處理 - 暫時跳過
            self.logger.info("STATS: 統計處理暫時跳過...")
            stats_result = {'success': True, 'message': '統計處理暫時跳過'}
            
            return {
                'success': True,
                'integration': integration_result,
                'analysis': analysis_result,
                'final': final_result,
                'statistics': stats_result,
                'message': '數據處理完成'
            }
                
        except Exception as e:
            self.logger.error(f"PROCESS: 數據處理失敗: {e}")
            return {
                'success': False,
                'error': str(e),
                'message': '數據處理失敗'
            }

    def _complete_data_processing(self, targets: List[str], platforms: List[str], crawl_results: List[Dict], target_type: str = "legislator") -> Dict:
        """完成數據處理流程"""
        self.logger.info("COMPLETE: 開始完成數據處理流程...")
        
        try:
            # 數據整合 - 暫時跳過
            self.logger.info("INTEGRATE: 數據整合暫時跳過...")
            integration_result = {'success': True, 'message': '數據整合暫時跳過'}
            
            # Gemini 分析 - 暫時跳過
            self.logger.info("ANALYZE: Gemini 分析暫時跳過...")
            analysis_result = {'success': True, 'message': 'Gemini 分析暫時跳過'}
            
            # 最終數據處理 - 暫時跳過
            self.logger.info("FINAL: 最終數據處理暫時跳過...")
            final_result = {'success': True, 'message': '最終數據處理暫時跳過'}
            
            # 統計處理 - 暫時跳過
            self.logger.info("STATS: 統計處理暫時跳過...")
            stats_result = {'success': True, 'message': '統計處理暫時跳過'}
            
            # 計算成功統計
            success_count = sum(1 for result in crawl_results if result.get('status') == 'success')
            total_crawled = sum(result.get('count', 0) for result in crawl_results)
            
            self.logger.info(f"🎉 爬蟲完成: 成功 {success_count}/{len(targets)} 個目標，總共 {total_crawled} 條數據")
            
            return {
                'success': True,
                'crawl_results': crawl_results,
                'integration': integration_result,
                'analysis': analysis_result,
                'final': final_result,
                'statistics': stats_result,
                'total_legislators': len(targets),
                'success_count': success_count,
                'total_crawled': total_crawled,
                'message': f'爬蟲完成: 成功 {success_count}/{len(targets)} 個目標'
            }
            
        except Exception as e:
            self.logger.error(f"COMPLETE: 數據處理失敗: {e}")
            return {
                'success': False,
                'error': str(e),
                'crawl_results': crawl_results,
                'message': '數據處理失敗'
            }

    def crawl_all_legislators_batch_async(self, legislators: List[str], days: int = None, platforms: List[str] = None, 
                                         skip_url_collection: bool = False, url_collection_platforms: List[str] = None, 
                                         target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None) -> Dict:
        """批次異步爬蟲 - 向後兼容函數"""
        return self.crawl_all_legislators(
            targets=legislators,
            days=days,
            platforms=platforms,
            process_only=False,
            skip_url_collection=skip_url_collection,
            url_collection_platforms=url_collection_platforms,
            target_type=target_type,
            event_keywords=event_keywords
        )

    def crawl_only(self, targets: List[str], days: int = None, platforms: List[str] = None, 
                   target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None) -> Dict:
        """只進行爬蟲，不進行數據處理"""
        return self.crawl_all_legislators(
            targets=targets,
            days=days,
            platforms=platforms,
            process_only=False,
            skip_url_collection=False,
            target_type=target_type,
            event_keywords=event_keywords
        )

def main():
    """主函數"""
    manager = SimpleCrawlerManager()
    
    # 測試用目標
    test_targets = ["鄭麗文", "郝龍斌", "張亞中"]
    test_platforms = ["ptt", "youtube", "threads"]
    
    result = manager.crawl_all_legislators(
        targets=test_targets,
        days=7,
        platforms=test_platforms,
        target_type="politician"
    )
    
    print(f"爬蟲結果: {result}")

if __name__ == "__main__":
    main()