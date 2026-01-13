# -*- coding: utf-8 -*-
"""
自動化每日黑話 RAG 生成器 v7.0 - 最新 GenAI SDK 漏斗管線版
目的：混合 NewsAPI, Wiki, 與社群數據，產出具備事實支撐的黑話 RAG。
"""

import os
import json
import re
import time
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Any, Optional

# 使用 Google 最新 GenAI SDK
from google import genai
from google.genai import types
from ddgs import DDGS
import requests
from dotenv import load_dotenv

# --- 1. 初始化與配置 ---
load_dotenv(Path(__file__).parent.parent.parent / ".env")
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

class Config:
    # 務必使用支援最新工具的模型
    MODEL_ID = "gemini-2.5-flash" 
    API_KEY = os.environ.get("GEMINI_API_KEY")
    NEWS_API_KEY = os.environ.get("NEWSAPI_KEY")
    SOCIAL_SITES = ["site:ptt.cc", "site:threads.net", "site:dcard.tw"]
    OUTPUT_DIR = Path(__file__).parent.parent / "outputs" / "daily_slang"

# --- 2. 混合採集器 ---
class HybridHarvester:
    def __init__(self):
        self.ddgs = DDGS()

    def fetch_wiki_and_social(self, query: str, is_social=False) -> str:
        """採集維基或社群討論"""
        search_query = query
        if is_social:
            search_query = f"{query} ({' OR '.join(Config.SOCIAL_SITES)})"
        
        try:
            logger.info(f"🌐 採集搜尋: {search_query}")
            results = list(self.ddgs.text(search_query, max_results=10))
            prefix = "[Social]" if is_social else "[Wiki/Web]"
            return "\n".join([f"{prefix} {r['title']}: {r['body']}" for r in results])
        except Exception as e:
            logger.warning(f"搜尋失敗: {e}")
            return ""

    def fetch_news_api(self, query: str) -> str:
        """採集 NewsAPI 事實"""
        if not Config.NEWS_API_KEY: return ""
        try:
            logger.info(f"📰 採集新聞: {query}")
            from_date = (datetime.now() - timedelta(days=14)).strftime('%Y-%m-%d')
            url = f"https://newsapi.org/v2/everything?q={query}&from={from_date}&sortBy=relevancy&apiKey={Config.NEWS_API_KEY}&language=zh"
            res = requests.get(url, timeout=10).json()
            articles = res.get("articles", [])
            return "\n".join([f"[NewsFact] {a['title']}: {a['description']}" for a in articles[:8]])
        except: return ""

# --- 3. 核心管線 ---
class SlangPipeline:
    def __init__(self):
        # 使用最新 Client 介面
        self.client = genai.Client(api_key=Config.API_KEY)
        self.harvester = HybridHarvester()

    def step1_discover_seeds(self, person_name: str) -> List[str]:
        """第一階段：利用 Google Search 工具找出暱稱種子"""
        logger.info(f"🔎 [Phase 1] 利用 Grounding 挖掘「{person_name}」暱稱...")

        # 定義最新版 Google Search 工具
        grounding_tool = types.Tool(google_search=types.GoogleSearch())

        prompt = f"找出台灣政治人物「{person_name}」在 PTT、Threads 上等等社群平台上的所有網路暱稱、代號、負面稱呼。請直接輸出 JSON 陣列，至少列出 10 個。"

        try:
            response = self.client.models.generate_content(
                model=Config.MODEL_ID,
                contents=prompt,
                config=types.GenerateContentConfig(tools=[grounding_tool])
            )
            # 提取 JSON
            match = re.search(r'\[.*\]', response.text, re.DOTALL)
            if match:
                raw_seeds = json.loads(match.group())

                # --- 關鍵優化：種子扁平化處理 ---
                flat_seeds = []
                for item in raw_seeds:
                    if isinstance(item, dict) and 'terms' in item:
                        # 如果是結構化資料，提取 terms 列表
                        flat_seeds.extend(item['terms'])
                    elif isinstance(item, str):
                        # 如果是字串，直接加入
                        flat_seeds.append(item)

                # 過濾掉太長的句子、重複詞和本名
                filtered_seeds = list(set([
                    s for s in flat_seeds
                    if len(s) < 10 and s != person_name and s not in Config.BLACKLIST
                ]))

                logger.info(f"✅ 扁平化後獲得 {len(filtered_seeds)} 個種子: {filtered_seeds[:5]}...")
                return filtered_seeds
            return []
        except Exception as e:
            logger.error(f"Seed 挖掘失敗: {e}")
            return [f"{person_name} 爭議"]

    def step2_harvest_everything(self, person_name: str, seeds: List[str]) -> str:
        """第二階段：手動雙重搜尋與資料採集"""
        logger.info(f"🌾 [Phase 2] 暴力採集事實與社群語料，包含暱稱: {seeds}")
        corpus = []
        
        # 1. 採集本名基礎資料 (維基 + 新聞)
        corpus.append(self.harvester.fetch_wiki_and_social(f"{person_name} 維基百科 爭議"))
        corpus.append(self.harvester.fetch_news_api(person_name))
        
        # 2. 針對「暱稱」執行雙重搜尋 (聯動搜尋)
        for seed in seeds[:5]:
            logger.info(f"🔗 聯動分析: {seed}")
            # 搜尋該暱稱在社群上的討論
            corpus.append(self.harvester.fetch_wiki_and_social(f"{person_name} {seed}", is_social=True))
            # 搜尋該暱稱是否出現在新聞中
            corpus.append(self.harvester.fetch_news_api(f"{person_name} {seed}"))
            time.sleep(1) # 保護請求
            
        return "\n\n".join([c for c in corpus if c])

    def step3_grand_synthesis(self, person_name: str, raw_material: str, date: str) -> List[Dict]:
        """第三階段：終極合成 RAG"""
        logger.info(f"🧠 [Phase 3] 終極合成中 (語料長度: {len(raw_material)})...")
        
        prompt = f"""
        任務：請根據以下由「新聞、維基、社群討論、暱稱聯動」彙整的原始語料，為立委「{person_name}」產出台灣政治黑話 RAG 知識庫。
        分析日期：{date}

        語言規範：
        1. 必須使用「台灣繁體中文」撰寫。
        2. 嚴禁出現粵語助詞（如：嘅、咩、係、冇）。
        3. 詞彙必須符合台灣 PTT、Threads 的在地用語習慣。

        過濾規範：
        1. 排除「說明、呼籲、反對、雙重標準、空白授權」等一般性政治詞彙。
        2. 優先提煉「具備指代意義」的代號（如：數字、動植物標籤、人名變體）。
        3. 專注於「網路黑話」而非正式政治批評。

        原始語料：
        {raw_material[:50000]}

        輸出 JSON 陣列，每個項目包含：
        1. "keyword": 黑話/暱稱名稱
        2. "logic_tuple": [對象]|[行為]|[態度]|[語氣]|[動作]
        3. "explanation": 50字內解釋。必須指出這對應新聞中哪個爭議事件，以及社群嘲諷點。
        4. "bias": NEGATIVE | POSITIVE | NEUTRAL
        6. "hotness": 熱度分數 (1-10，根據出現頻率自動計算)
        """
        
        try:
            response = self.client.models.generate_content(
                model=Config.MODEL_ID,
                contents=prompt
            )
            match = re.search(r'\[.*\]', response.text, re.DOTALL)
            if match:
                data = json.loads(match.group())
                for item in data:
                    item['source_person'] = person_name
                    item['date'] = date

                    # --- 熱度評分機制 ---
                    keyword = item.get('keyword', '')
                    if keyword:
                        # 計算關鍵字在原始語料中的出現次數
                        hotness_score = raw_material.upper().count(keyword.upper())
                        # 標準化到 1-10 分 (對數尺度，避免極端值)
                        item['hotness'] = min(10, max(1, int(hotness_score ** 0.5)))
                    else:
                        item['hotness'] = 1

                return data
            return []
        except Exception as e:
            logger.error(f"合成失敗: {e}")
            return []

# --- 4. 執行 ---
def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--person", default="徐巧芯")
    args = parser.parse_args()

    Config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    date_str = datetime.now().strftime("%Y%m%d")

    pipeline = SlangPipeline()
    
    # 執行漏斗
    seeds = pipeline.step1_discover_seeds(args.person)
    logger.info(f"🎯 發現標籤: {seeds}")
    
    raw_material = pipeline.step2_harvest_everything(args.person, seeds)
    
    final_rag = pipeline.step3_grand_synthesis(args.person, raw_material, date_str)
    
    if final_rag:
        out_file = Config.OUTPUT_DIR / f"enhanced_slang_{args.person}_{date_str}.json"
        with open(out_file, 'w', encoding='utf-8') as f:
            json.dump(final_rag, f, ensure_ascii=False, indent=2)
        logger.info(f"✨ 完成！結果存於 {out_file}")

if __name__ == "__main__":
    main()