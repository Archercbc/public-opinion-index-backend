# -*- coding: utf-8 -*-
"""
自動化每日黑話 RAG 生成器 v8.0 - 閉迴路主動學習版
目的：混合 NewsAPI, Wiki, 與社群數據，產出具備事實支撐的黑話 RAG。
新增功能：
1. 自動從 MongoDB 讀取立委列表
2. 生成更完整、更豐富的內容（所有相關詞彙、新聞、事件）
3. 輸出格式改為 Golden RAG 格式（【術語】|【對象】|【極性】|【判定】）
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
from pymongo import MongoClient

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
    MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017/")
    DB_NAME = os.environ.get("DB_NAME", "legislator_recall")
    COLLECTION_NAME = "legislators"

# --- 2. 混合採集器 ---
class HybridHarvester:
    def __init__(self):
        self.ddgs = DDGS()

    def fetch_wiki_and_social(self, query: str, is_social=False) -> str:
        """採集維基或社群討論（帶重試機制）"""
        search_query = query
        if is_social:
            search_query = f"{query} ({' OR '.join(Config.SOCIAL_SITES)})"
        
        # 🔥 添加重試機制（最多重試 3 次）
        max_retries = 3
        for attempt in range(max_retries):
            try:
                logger.info(f"🌐 採集搜尋: {search_query}")
                results = list(self.ddgs.text(search_query, max_results=10))
                prefix = "[Social]" if is_social else "[Wiki/Web]"
                content = "\n".join([f"{prefix} {r['title']}: {r['body']}" for r in results])
                if content:
                    return content
                # 如果結果為空，繼續重試
                if attempt < max_retries - 1:
                    logger.debug(f"   搜尋結果為空，重試 ({attempt + 1}/{max_retries})...")
                    time.sleep(1)
                    continue
                return ""
            except Exception as e:
                error_msg = str(e)
                # 檢查是否為可重試的錯誤（超時、429、503）
                is_retryable = (
                    'timeout' in error_msg.lower() or
                    '429' in error_msg or
                    '503' in error_msg or
                    'TimeoutException' in error_msg
                )
                
                if attempt < max_retries - 1 and is_retryable:
                    wait_time = (attempt + 1) * 2  # 2秒、4秒、6秒
                    logger.debug(f"   搜尋失敗（可重試），等待 {wait_time} 秒後重試 ({attempt + 1}/{max_retries}): {error_msg[:100]}")
                    time.sleep(wait_time)
                    continue
                else:
                    # 最後一次嘗試或不可重試的錯誤
                    logger.warning(f"搜尋失敗: {error_msg[:200]}")
                    return ""
        
        return ""

    def fetch_news_api(self, query: str) -> str:
        """採集 NewsAPI 事實（帶重試機制）"""
        if not Config.NEWS_API_KEY: 
            return ""
        
        # 🔥 添加重試機制（最多重試 3 次）
        max_retries = 3
        for attempt in range(max_retries):
            try:
                logger.info(f"📰 採集新聞: {query}")
                from_date = (datetime.now() - timedelta(days=14)).strftime('%Y-%m-%d')
                url = f"https://newsapi.org/v2/everything?q={query}&from={from_date}&sortBy=relevancy&apiKey={Config.NEWS_API_KEY}&language=zh"
                res = requests.get(url, timeout=15).json()  # 增加超時時間到 15 秒
                
                # 檢查 API 錯誤
                if res.get('status') == 'error':
                    error_msg = res.get('message', 'Unknown error')
                    logger.warning(f"   NewsAPI 錯誤: {error_msg}")
                    return ""
                
                articles = res.get("articles", [])
                content = "\n".join([f"[NewsFact] {a['title']}: {a['description']}" for a in articles[:8]])
                if content:
                    return content
                return ""
            except requests.exceptions.Timeout:
                if attempt < max_retries - 1:
                    wait_time = (attempt + 1) * 2
                    logger.debug(f"   NewsAPI 超時，等待 {wait_time} 秒後重試 ({attempt + 1}/{max_retries})...")
                    time.sleep(wait_time)
                    continue
                logger.warning(f"   NewsAPI 超時（已重試 {max_retries} 次）")
                return ""
            except Exception as e:
                error_msg = str(e)
                # 檢查是否為可重試的錯誤
                is_retryable = (
                    'timeout' in error_msg.lower() or
                    '429' in error_msg or
                    '503' in error_msg
                )
                
                if attempt < max_retries - 1 and is_retryable:
                    wait_time = (attempt + 1) * 2
                    logger.debug(f"   NewsAPI 錯誤（可重試），等待 {wait_time} 秒後重試 ({attempt + 1}/{max_retries}): {error_msg[:100]}")
                    time.sleep(wait_time)
                    continue
                logger.warning(f"   NewsAPI 錯誤: {error_msg[:200]}")
                return ""
        
        return ""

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
                BLACKLIST = ["說明", "呼籲", "反對", "雙重標準", "空白授權"]
                filtered_seeds = list(set([
                    s for s in flat_seeds
                    if len(s) < 10 and s != person_name and s not in BLACKLIST
                ]))

                logger.info(f"✅ 扁平化後獲得 {len(filtered_seeds)} 個種子: {filtered_seeds[:5]}...")
                return filtered_seeds
            return []
        except Exception as e:
            logger.error(f"Seed 挖掘失敗: {e}")
            return [f"{person_name} 爭議"]

    def step2_harvest_everything(self, person_name: str, seeds: List[str]) -> str:
        """第二階段：手動雙重搜尋與資料採集（增強版 - 更完整的採集）"""
        logger.info(f"🌾 [Phase 2] 暴力採集事實與社群語料，包含暱稱: {seeds}")
        corpus = []
        
        # 1. 採集本名基礎資料（多角度）
        logger.info(f"📚 採集基礎資料: {person_name}")
        corpus.append(self.harvester.fetch_wiki_and_social(f"{person_name} 維基百科 爭議 事件"))
        corpus.append(self.harvester.fetch_wiki_and_social(f"{person_name} 罷免 爭議"))
        corpus.append(self.harvester.fetch_news_api(person_name))
        corpus.append(self.harvester.fetch_news_api(f"{person_name} 爭議"))
        corpus.append(self.harvester.fetch_news_api(f"{person_name} 罷免"))
        time.sleep(1)
        
        # 2. 針對「暱稱」執行雙重搜尋（擴展到所有種子）
        for seed in seeds[:10]:  # 擴展到前 10 個種子
            logger.info(f"🔗 聯動分析: {seed}")
            # 搜尋該暱稱在社群上的討論
            corpus.append(self.harvester.fetch_wiki_and_social(f"{person_name} {seed}", is_social=True))
            corpus.append(self.harvester.fetch_wiki_and_social(f"{seed} 意思 PTT Threads", is_social=True))
            # 搜尋該暱稱是否出現在新聞中
            corpus.append(self.harvester.fetch_news_api(f"{person_name} {seed}"))
            corpus.append(self.harvester.fetch_news_api(f"{seed} 爭議"))
            time.sleep(1)  # 保護請求
        
        # 3. 採集相關事件和爭議
        logger.info(f"📰 採集相關事件")
        corpus.append(self.harvester.fetch_wiki_and_social(f"{person_name} 事件 新聞 2024 2025"))
        corpus.append(self.harvester.fetch_news_api(f"{person_name} 事件"))
        
        return "\n\n".join([c for c in corpus if c])

    def step3_grand_synthesis(self, person_name: str, raw_material: str, date: str, 
                              positive_party: str = "國民黨", negative_party: str = "民進黨") -> List[Dict]:
        """第三階段：終極合成 RAG（Golden RAG 格式）"""
        logger.info(f"🧠 [Phase 3] 終極合成中 (語料長度: {len(raw_material)})...")
        
        prompt = f"""
        任務：請根據以下由「新聞、維基、社群討論、暱稱聯動」彙整的原始語料，為立委「{person_name}」產出台灣政治黑話 RAG 知識庫。
        分析日期：{date}
        上下文：{person_name} 屬於 {positive_party} 陣營，罷免案中 {positive_party} 為友方，{negative_party} 為敵方。

        語言規範：
        1. 必須使用「台灣繁體中文」撰寫。
        2. 嚴禁出現粵語助詞（如：嘅、咩、係、冇）。
        3. 詞彙必須符合台灣 PTT、Threads 的在地用語習慣。

        過濾規範：
        1. 排除「說明、呼籲、反對、雙重標準、空白授權」等一般性政治詞彙。
        2. 優先提煉「具備指代意義」的代號（如：數字、動植物標籤、人名變體）。
        3. 專注於「網路黑話」而非正式政治批評。
        4. 必須提取所有相關詞彙、事件名稱、爭議標籤。

        原始語料：
        {raw_material[:50000]}

        輸出 JSON 陣列，每個項目包含：
        1. "keyword": 黑話/暱稱/事件名稱（單一關鍵字）
        2. "related_keywords": 相關關鍵字列表（如：["900", "九百芯", "900芯"]）
        3. "object": 對象類型（如：友方(藍營)、敵方(綠營)、{person_name}）
        4. "action": 動作類型（如：負面嘲諷、攻擊、支持）
        5. "label": POSITIVE | NEGATIVE | NEUTRAL | LOGIC_GATE
        6. "meaning": 完整解釋（100字內）。必須指出這對應新聞中哪個爭議事件，以及社群嘲諷點。
        7. "logic_gate": 如果是 LOGIC_GATE，提供分支判斷規則（可選）
        8. "importance": high | medium | low（根據熱度和影響力）
        9. "source_events": 來源事件描述（可選）
        """
        
        try:
            response = self.client.models.generate_content(
                model=Config.MODEL_ID,
                contents=prompt
            )
            match = re.search(r'\[.*\]', response.text, re.DOTALL)
            if match:
                data = json.loads(match.group())
                golden_rag_items = []
                
                for item in data:
                    keyword = item.get('keyword', '')
                    if not keyword:
                        continue
                    
                    # 提取相關關鍵字
                    related_keywords = item.get('related_keywords', [])
                    if not related_keywords:
                        related_keywords = [keyword]
                    
                    # 確定對象類型
                    object_type = item.get('object', person_name)
                    if '友方' in object_type or positive_party in object_type or person_name in object_type:
                        object_type = f"友方({positive_party})"
                    elif '敵方' in object_type or negative_party in object_type:
                        object_type = f"敵方({negative_party})"
                    
                    # 確定標籤
                    label = item.get('label', 'NEGATIVE')
                    if label not in ['POSITIVE', 'NEGATIVE', 'NEUTRAL', 'LOGIC_GATE']:
                        # 根據 bias 轉換
                        bias = item.get('bias', 'NEGATIVE')
                        label = 'NEGATIVE' if bias == 'NEGATIVE' else ('POSITIVE' if bias == 'POSITIVE' else 'NEUTRAL')
                    
                    # 構建 Golden RAG 格式
                    meaning = item.get('meaning', item.get('explanation', ''))
                    importance = item.get('importance', 'high')
                    
                    # 計算熱度
                    hotness_score = raw_material.upper().count(keyword.upper())
                    if hotness_score > 5:
                        importance = 'high'
                    elif hotness_score > 2:
                        importance = 'medium'
                    else:
                        importance = 'low'
                    
                    golden_item = {
                        'keywords': related_keywords,  # 所有相關關鍵字
                        'label': label,
                        'meaning': meaning,
                        'object': object_type,
                        'action': item.get('action', '攻擊'),
                        'importance': importance,
                        'source_person': person_name,
                        'date': date,
                        'logic_gate': item.get('logic_gate', ''),
                        'source_events': item.get('source_events', '')
                    }
                    
                    golden_rag_items.append(golden_item)

                logger.info(f"✅ 生成 {len(golden_rag_items)} 個 Golden RAG 條目")
                return golden_rag_items
            return []
        except Exception as e:
            logger.error(f"合成失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return []

# --- 4. MongoDB 輔助函數 ---
def get_all_legislators_from_mongodb() -> List[str]:
    """從 MongoDB 讀取所有立委名稱"""
    try:
        client = MongoClient(Config.MONGO_URI)
        db = client[Config.DB_NAME]
        collection = db[Config.COLLECTION_NAME]
        
        # 查詢所有有 recall_data 的立委
        query = {'recall_data': {'$exists': True, '$ne': None}}
        legislators = collection.distinct('name', query)
        client.close()
        
        logger.info(f"✅ 從 MongoDB 讀取 {len(legislators)} 位立委")
        return legislators
    except Exception as e:
        logger.error(f"❌ MongoDB 讀取失敗: {e}")
        return []

def get_legislator_party(person_name: str) -> tuple:
    """獲取立委的政黨資訊（用於判斷友方/敵方）"""
    try:
        client = MongoClient(Config.MONGO_URI)
        db = client[Config.DB_NAME]
        collection = db[Config.COLLECTION_NAME]
        
        legislator = collection.find_one({'name': person_name})
        client.close()
        
        if legislator:
            party = legislator.get('party', '')
            # 根據政黨判斷友方/敵方（預設：國民黨為友方，民進黨為敵方）
            if '國民黨' in party or 'KMT' in party:
                return ('國民黨', '民進黨')
            elif '民進黨' in party or 'DPP' in party:
                return ('民進黨', '國民黨')
            else:
                # 其他政黨預設為友方（罷免案中通常是被罷免方）
                return ('國民黨', '民進黨')
        
        return ('國民黨', '民進黨')  # 預設值
    except Exception as e:
        logger.warning(f"⚠️  無法獲取 {person_name} 的政黨資訊: {e}")
        return ('國民黨', '民進黨')

# --- 5. 執行 ---
def main():
    import argparse
    parser = argparse.ArgumentParser(description="自動化每日黑話 RAG 生成器 v8.0")
    parser.add_argument("--person", type=str, help="指定立委名稱（如不指定則從 MongoDB 讀取所有）")
    parser.add_argument("--all", action="store_true", help="為所有立委生成 RAG")
    parser.add_argument("--output-format", choices=["json", "golden"], default="golden", 
                       help="輸出格式：json（舊格式）或 golden（Golden RAG 格式）")
    args = parser.parse_args()

    Config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    date_str = datetime.now().strftime("%Y%m%d")

    # 確定要處理的立委列表
    if args.all:
        legislators = get_all_legislators_from_mongodb()
        if not legislators:
            logger.error("❌ 無法從 MongoDB 讀取立委列表")
            return
    elif args.person:
        legislators = [args.person]
    else:
        # 預設只處理徐巧芯
        legislators = ["徐巧芯"]

    pipeline = SlangPipeline()
    
    all_results = {}
    
    for person_name in legislators:
        logger.info(f"\n{'='*80}")
        logger.info(f"🎯 處理立委: {person_name}")
        logger.info(f"{'='*80}")
        
        try:
            # 獲取政黨資訊
            positive_party, negative_party = get_legislator_party(person_name)
            logger.info(f"   政黨資訊: {positive_party} (友方) vs {negative_party} (敵方)")
            
            # 執行漏斗
            seeds = pipeline.step1_discover_seeds(person_name)
            logger.info(f"🎯 發現 {len(seeds)} 個種子: {seeds[:5]}...")
            
            raw_material = pipeline.step2_harvest_everything(person_name, seeds)
            
            final_rag = pipeline.step3_grand_synthesis(
                person_name, raw_material, date_str, 
                positive_party=positive_party, 
                negative_party=negative_party
            )
            
            if final_rag:
                all_results[person_name] = final_rag
                
                # 保存個別文件
                out_file = Config.OUTPUT_DIR / f"enhanced_slang_{person_name}_{date_str}.json"
                with open(out_file, 'w', encoding='utf-8') as f:
                    json.dump(final_rag, f, ensure_ascii=False, indent=2)
                logger.info(f"✨ {person_name} 完成！結果存於 {out_file}")
            else:
                logger.warning(f"⚠️  {person_name} 未生成任何 RAG 條目")
        
        except Exception as e:
            logger.error(f"❌ 處理 {person_name} 時發生錯誤: {e}")
            import traceback
            logger.error(traceback.format_exc())
            continue
    
    # 保存合併結果
    if all_results:
        merged_file = Config.OUTPUT_DIR / f"enhanced_slang_all_{date_str}.json"
        with open(merged_file, 'w', encoding='utf-8') as f:
            json.dump(all_results, f, ensure_ascii=False, indent=2)
        logger.info(f"\n✅ 所有結果已合併保存至: {merged_file}")
        logger.info(f"   共處理 {len(all_results)} 位立委")

if __name__ == "__main__":
    main()