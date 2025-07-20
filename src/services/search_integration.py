"""
搜尋引擎整合服務
整合Google搜尋和其他搜尋引擎，為AI助手提供外部資訊
"""

import os
import json
import logging
import requests
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
import time

logger = logging.getLogger(__name__)

class SearchIntegration:
    """搜尋引擎整合服務"""
    
    def __init__(self):
        # Google Custom Search API 配置
        self.google_api_key = os.getenv('GOOGLE_SEARCH_API_KEY', '')
        self.google_cse_id = os.getenv('GOOGLE_CSE_ID', '')
        self.google_search_url = "https://www.googleapis.com/customsearch/v1"
        
        # 備用搜尋API (SerpAPI)
        self.serp_api_key = os.getenv('SERP_API_KEY', '')
        self.serp_search_url = "https://serpapi.com/search"
        
        # 新聞API配置
        self.news_api_key = os.getenv('NEWS_API_KEY', '')
        self.news_api_url = "https://newsapi.org/v2/everything"
        
        # 緩存配置
        self.cache_duration = 3600  # 1小時
        self.search_cache: Dict[str, Dict[str, Any]] = {}
        
        # 檢查API配置
        self._check_api_config()
    
    def _check_api_config(self):
        """檢查API配置"""
        if not self.google_api_key:
            logger.warning("Google Search API Key 未配置")
        if not self.google_cse_id:
            logger.warning("Google Custom Search Engine ID 未配置")
        if not self.serp_api_key:
            logger.warning("SerpAPI Key 未配置")
        if not self.news_api_key:
            logger.warning("News API Key 未配置")
    
    def search_google(self, query: str, num_results: int = 5) -> List[Dict[str, Any]]:
        """使用Google Custom Search API搜尋"""
        if not self.google_api_key or not self.google_cse_id:
            logger.warning("Google Search API 未配置，使用備用搜尋")
            return self.search_serp(query, num_results)
        
        try:
            params = {
                'key': self.google_api_key,
                'cx': self.google_cse_id,
                'q': query,
                'num': min(num_results, 10),  # Google CSE 最多10個結果
                'dateRestrict': 'm1',  # 限制為最近1個月
                'sort': 'date'  # 按日期排序
            }
            
            response = requests.get(self.google_search_url, params=params, timeout=10)
            response.raise_for_status()
            
            data = response.json()
            results = []
            
            if 'items' in data:
                for item in data['items']:
                    result = {
                        'title': item.get('title', ''),
                        'snippet': item.get('snippet', ''),
                        'link': item.get('link', ''),
                        'source': 'google',
                        'timestamp': datetime.now().isoformat()
                    }
                    results.append(result)
            
            logger.info(f"Google搜尋完成: {query} -> {len(results)} 結果")
            return results
            
        except Exception as e:
            logger.error(f"Google搜尋失敗: {e}")
            return self.search_serp(query, num_results)
    
    def search_serp(self, query: str, num_results: int = 5) -> List[Dict[str, Any]]:
        """使用SerpAPI搜尋（備用）"""
        if not self.serp_api_key:
            logger.warning("SerpAPI 未配置，返回空結果")
            return []
        
        try:
            params = {
                'api_key': self.serp_api_key,
                'q': query,
                'num': num_results,
                'gl': 'tw',  # 台灣地區
                'hl': 'zh-tw'  # 繁體中文
            }
            
            response = requests.get(self.serp_search_url, params=params, timeout=10)
            response.raise_for_status()
            
            data = response.json()
            results = []
            
            if 'organic_results' in data:
                for item in data['organic_results']:
                    result = {
                        'title': item.get('title', ''),
                        'snippet': item.get('snippet', ''),
                        'link': item.get('link', ''),
                        'source': 'serp',
                        'timestamp': datetime.now().isoformat()
                    }
                    results.append(result)
            
            logger.info(f"SerpAPI搜尋完成: {query} -> {len(results)} 結果")
            return results
            
        except Exception as e:
            logger.error(f"SerpAPI搜尋失敗: {e}")
            return []
    
    def search_news(self, query: str, num_results: int = 5) -> List[Dict[str, Any]]:
        """搜尋新聞"""
        if not self.news_api_key:
            logger.warning("News API 未配置")
            return []
        
        try:
            # 添加台灣相關關鍵詞
            enhanced_query = f"{query} 台灣 立委 政治"
            
            params = {
                'apiKey': self.news_api_key,
                'q': enhanced_query,
                'pageSize': num_results,
                'language': 'zh',
                'sortBy': 'publishedAt',
                'from': (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d')
            }
            
            response = requests.get(self.news_api_url, params=params, timeout=10)
            response.raise_for_status()
            
            data = response.json()
            results = []
            
            if data.get('status') == 'ok' and 'articles' in data:
                for article in data['articles']:
                    result = {
                        'title': article.get('title', ''),
                        'snippet': article.get('description', ''),
                        'link': article.get('url', ''),
                        'source': article.get('source', {}).get('name', ''),
                        'published_at': article.get('publishedAt', ''),
                        'search_type': 'news',
                        'timestamp': datetime.now().isoformat()
                    }
                    results.append(result)
            
            logger.info(f"新聞搜尋完成: {query} -> {len(results)} 結果")
            return results
            
        except Exception as e:
            logger.error(f"新聞搜尋失敗: {e}")
            return []
    
    def search_legislator_news(self, legislator_name: str, days: int = 7) -> List[Dict[str, Any]]:
        """搜尋特定立委的新聞"""
        query = f"{legislator_name} 立委 新聞"
        return self.search_news(query, 10)
    
    def search_keyword_context(self, keyword: str, legislator_name: str = "") -> List[Dict[str, Any]]:
        """搜尋關鍵詞的上下文資訊"""
        if legislator_name:
            query = f"{legislator_name} {keyword} 討論 評論"
        else:
            query = f"{keyword} 立委 政治 討論"
        
        # 組合多個搜尋結果
        results = []
        
        # 一般搜尋
        general_results = self.search_google(query, 5)
        results.extend(general_results)
        
        # 新聞搜尋
        news_results = self.search_news(query, 5)
        results.extend(news_results)
        
        # 去重並排序
        unique_results = self._deduplicate_results(results)
        return unique_results[:10]  # 返回前10個結果
    
    def _deduplicate_results(self, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """去重搜尋結果"""
        seen_links = set()
        unique_results = []
        
        for result in results:
            link = result.get('link', '')
            if link and link not in seen_links:
                seen_links.add(link)
                unique_results.append(result)
        
        return unique_results
    
    def get_cached_search(self, query: str) -> Optional[List[Dict[str, Any]]]:
        """獲取緩存的搜尋結果"""
        if query in self.search_cache:
            cache_entry = self.search_cache[query]
            cache_time = datetime.fromisoformat(cache_entry['timestamp'])
            
            if (datetime.now() - cache_time).seconds < self.cache_duration:
                return cache_entry['results']
        
        return None
    
    def cache_search_results(self, query: str, results: List[Dict[str, Any]]):
        """緩存搜尋結果"""
        self.search_cache[query] = {
            'results': results,
            'timestamp': datetime.now().isoformat()
        }
    
    def search_with_cache(self, query: str, search_type: str = 'general') -> List[Dict[str, Any]]:
        """帶緩存的搜尋"""
        # 檢查緩存
        cached_results = self.get_cached_search(query)
        if cached_results:
            logger.info(f"使用緩存結果: {query}")
            return cached_results
        
        # 執行搜尋
        if search_type == 'news':
            results = self.search_news(query, 10)
        elif search_type == 'legislator':
            results = self.search_google(query, 10)
        else:
            results = self.search_google(query, 10)
        
        # 緩存結果
        self.cache_search_results(query, results)
        
        return results
    
    def format_search_results_for_ai(self, results: List[Dict[str, Any]]) -> str:
        """格式化搜尋結果供AI使用"""
        if not results:
            return "未找到相關資訊。"
        
        formatted_text = "根據搜尋結果，以下是相關資訊：\n\n"
        
        for i, result in enumerate(results[:5], 1):  # 只使用前5個結果
            title = result.get('title', '無標題')
            snippet = result.get('snippet', '無摘要')
            source = result.get('source', '未知來源')
            
            formatted_text += f"{i}. **{title}**\n"
            formatted_text += f"   來源: {source}\n"
            formatted_text += f"   摘要: {snippet}\n\n"
        
        return formatted_text
    
    def search_trending_topics(self) -> List[Dict[str, Any]]:
        """搜尋熱門話題"""
        trending_queries = [
            "立委 罷免 最新",
            "政治人物 爭議 新聞",
            "立法院 法案 討論",
            "台灣 政治 熱門話題"
        ]
        
        all_results = []
        for query in trending_queries:
            results = self.search_with_cache(query, 'news')
            all_results.extend(results)
        
        # 去重並返回
        return self._deduplicate_results(all_results)[:10]
    
    def get_legislator_background(self, legislator_name: str) -> Dict[str, Any]:
        """獲取立委背景資訊"""
        queries = [
            f"{legislator_name} 立委 簡介",
            f"{legislator_name} 政治經歷",
            f"{legislator_name} 選區 政黨"
        ]
        
        background_info = {
            'name': legislator_name,
            'search_results': [],
            'summary': ''
        }
        
        for query in queries:
            results = self.search_with_cache(query, 'general')
            background_info['search_results'].extend(results)
        
        # 去重
        background_info['search_results'] = self._deduplicate_results(background_info['search_results'])
        
        # 生成摘要
        if background_info['search_results']:
            background_info['summary'] = self.format_search_results_for_ai(background_info['search_results'])
        
        return background_info 