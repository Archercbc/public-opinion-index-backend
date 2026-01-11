# -*- coding: utf-8 -*-
"""
自動化每日黑話 RAG 生成器 v3.0
每天總結台灣政治網路黑話，自動生成結構化 RAG 知識庫

主要改進：
1. 多源資料整合：NewsAPI + DuckDuckGo 搜尋
2. 邏輯五元組格式：[對象]|[行為]|[態度]|[語氣]|[動作]
3. ChromaDB 分層儲存：Daily RAG Collection
4. Ollama 本地模型支援（預設 qwen2.5:14b）
5. 自動化每日閉環流程

使用方式：
python auto_daily_slang_rag.py                    # 分析今天
python auto_daily_slang_rag.py --date 20241225    # 指定日期
python auto_daily_slang_rag.py --person 徐巧芯     # 聚焦人物

輸出檔案：
- daily_slang_YYYYMMDD.json: 詳細黑話資料
- daily_slang_rag_YYYYMMDD.json: RAG 格式資料
- daily_slang_report_YYYYMMDD.md: 分析報告
- ChromaDB Collection: political_daily_slang
"""

import os
import json
import re
import time
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Any, Optional
import requests

# 第三方庫
try:
    import ollama
    from tqdm import tqdm
    from dotenv import load_dotenv
    from ddgs import DDGS
except ImportError as e:
    print(f"❌ 缺少必要套件: {e}")
    print("請安裝: pip install ollama tqdm python-dotenv ddgs")
    exit(1)

# --- 載入環境變數 ---
# 載入 backend/.env 檔案
env_path = Path(__file__).parent.parent.parent / ".env"
load_dotenv(env_path)

# --- API 設定 ---
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:14b")
NEWSAPI_KEY = os.environ.get("NEWSAPI_KEY", "4391b18abb594410a8a1e48649948c5b")  # NewsAPI 金鑰

# 檢查 Ollama 服務是否可用
try:
    ollama.list()
    print(f"✅ Ollama 服務正常，使用模型: {OLLAMA_MODEL}")
except Exception as e:
    print(f"❌ Ollama 服務不可用: {e}")
    print("請確保 Ollama 已安裝並運行")
    exit(1)

# --- 常數設定 ---
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent  # backend/analytics/scripts -> 專案根目錄
OUTPUT_DIR = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "daily_slang"
CRAWLER_DIR = PROJECT_ROOT / "crawler"

# AI 模型設定已移至 API 設定區塊

# --- 輔助函數 ---
def try_parse_json(text: str) -> Optional[Any]:
    """嘗試解析 JSON 內容"""
    if not text or not isinstance(text, str):
        return None
    try:
        text = re.sub(r'^```json\s*|\s*```$', '', text.strip())
        return json.loads(text)
    except json.JSONDecodeError:
        return None

# 移除社群媒體資料處理功能

def search_duckduckgo(query: str, max_results: int = 10) -> str:
    """使用 DuckDuckGo 搜尋台灣政治相關內容"""
    try:
        print(f"🔍 使用 DuckDuckGo 搜尋: {query}")
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=max_results))

        content_parts = []
        for i, result in enumerate(results[:max_results], 1):
            title = result.get('title', '')
            body = result.get('body', '')
            if title or body:
                content_parts.append(f"結果 {i}:\n標題：{title}\n內容：{body[:500]}...")

        combined_content = "\n\n".join(content_parts)
        print(f"✅ DuckDuckGo 搜尋完成，獲取 {len(results)} 條結果")
        return combined_content if combined_content else "DuckDuckGo 搜尋無結果"

    except Exception as e:
        print(f"❌ DuckDuckGo 搜尋失敗: {e}")
        return f"DuckDuckGo 搜尋錯誤: {str(e)}"

def fetch_recent_news_from_newsapi(query: str = "徐巧芯 OR 罷免 OR 側翼 OR 政黑 OR 民進黨 OR 國民黨 OR 賴清德 OR 侯友宜 OR 柯文哲 OR 政治", days_back: int = 1) -> str:
    """從 NewsAPI 獲取最近新聞"""
    if not NEWSAPI_KEY or NEWSAPI_KEY == "YOUR_NEWSAPI_KEY_HERE":
        return "NewsAPI 金鑰未設定"

    try:
        # 計算日期範圍
        end_date = datetime.now()
        start_date = end_date - timedelta(days=days_back)

        url = (
            f"https://newsapi.org/v2/everything?"
            f"q={query}&"
            f"from={start_date.strftime('%Y-%m-%d')}&"
            f"to={end_date.strftime('%Y-%m-%d')}&"
            f"sortBy=publishedAt&"
            f"language=zh&"
            f"pageSize=20&"
            f"apiKey={NEWSAPI_KEY}"
        )

        response = requests.get(url, timeout=30)
        response.raise_for_status()
        data = response.json()

        articles = data.get("articles", [])
        news_items = []

        for article in articles[:10]:  # 限制為前10條
            title = article.get("title", "")
            description = article.get("description", "")
            content = article.get("content", "")
            published_at = article.get("publishedAt", "")
            source_name = article.get("source", {}).get("name", "")

            if title and published_at:
                try:
                    date_obj = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
                    formatted_date = date_obj.strftime("%Y-%m-%d")

                    # 組合標題、描述和內容
                    full_content = f"標題：{title}\n"
                    if description:
                        full_content += f"摘要：{description}\n"
                    if content:
                        # NewsAPI 的 content 通常有字數限制，移除結尾的 [...]
                        content = content.split("[")[0].strip()
                        full_content += f"內容：{content}\n"
                    full_content += f"來源：{source_name}\n日期：{formatted_date}\n"

                    news_items.append(full_content)
                except ValueError:
                    formatted_date = published_at.split('T')[0]
                    full_content = f"標題：{title}\n"
                    if description:
                        full_content += f"摘要：{description}\n"
                    if content:
                        content = content.split("[")[0].strip()
                        full_content += f"內容：{content}\n"
                    full_content += f"來源：{source_name}\n日期：{formatted_date}\n"

                    news_items.append(full_content)

        return "\n".join(news_items) if news_items else "近期無相關新聞"

    except Exception as e:
        return f"NewsAPI 查詢錯誤: {str(e)}"

def extract_daily_slang_with_ai(news_content: str, target_date: str) -> List[Dict[str, Any]]:
    """使用 AI 提取每日黑話"""
    if not news_content.strip():
        return []

    prompt = f"""你是一位精通台灣政治社群文化的專家。請分析以下新聞內容，找出今日最熱門的政治代稱、縮寫或負面攻擊黑話。

新聞資料：{news_content[:4000] if news_content else "無"}
分析日期：{target_date}

請為每個黑話生成一條【邏輯判定規則】，格式如下：

{{
    "keyword": "黑話術語",
    "logic_tuple": "[對象]|[行為]|[態度]|[語氣]|[動作]",
    "explanation": "為什麼這樣判定？背景是什麼？（50字內）",
    "bias": "POSITIVE|NEGATIVE|NEUTRAL",
    "category": "人物|事件|政策|其他",
    "frequency": "高|中|低"
}}

範例：
{{
    "keyword": "466",
    "logic_tuple": "徐巧芯|財產爭議|攻擊友軍|嘲諷|無動作",
    "explanation": "466 是徐巧芯家族早餐店事件的金額，通常用於嘲諷其誠信。",
    "bias": "NEGATIVE",
    "category": "人物",
    "frequency": "高"
}}

重點要求：
- 只提取真正熱門且有政治脈絡的黑話
- bias 必須是 POSITIVE（挺罷免/反對綠營）、NEGATIVE（反罷免/反對藍營）或 NEUTRAL
- logic_tuple 必須嚴格遵循 [對象]|[行為]|[態度]|[語氣]|[動作] 格式
- 優先提取 PTT 政黑版常見的縮寫和梗

請只返回 JSON 陣列，不要其他說明。"""

    try:
        print(f"🔍 使用 Ollama 模型: {OLLAMA_MODEL}")
        response = ollama.chat(
            model=OLLAMA_MODEL,
            messages=[{'role': 'user', 'content': prompt}],
            options={
                'temperature': 0.7,
                'top_p': 0.9,
                'num_predict': 1000,  # 限制輸出長度
            }
        )

        slang_list = try_parse_json(response['message']['content'])
        if isinstance(slang_list, list):
            # 驗證和清理資料
            validated_slang = []
            for item in slang_list:
                if isinstance(item, dict) and all(key in item for key in ['keyword', 'logic_tuple', 'bias']):
                    # 確保 bias 是有效值
                    if item['bias'] not in ['POSITIVE', 'NEGATIVE', 'NEUTRAL']:
                        item['bias'] = 'NEUTRAL'
                    # 確保 category 有預設值
                    if 'category' not in item:
                        item['category'] = '其他'
                    # 確保 frequency 有預設值
                    if 'frequency' not in item:
                        item['frequency'] = '中'
                    # 確保 source 有預設值
                    if 'source' not in item:
                        item['source'] = '綜合'
                    # 添加日期
                    item['date'] = target_date
                    validated_slang.append(item)

            return validated_slang
        else:
            print("❌ AI 返回的不是有效 JSON 陣列")
            return []

    except Exception as e:
        print(f"❌ AI 提取黑話時發生錯誤: {e}")
        return []

def save_daily_slang_rag(slang_data: List[Dict[str, Any]], target_date: str):
    """儲存每日黑話 RAG 資料"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # 儲存詳細的 JSON 檔案
    json_file = OUTPUT_DIR / f"daily_slang_{target_date}.json"
    with open(json_file, 'w', encoding='utf-8') as f:
        json.dump(slang_data, f, ensure_ascii=False, indent=2)

    # 儲存簡化的 RAG 格式（適用於向量資料庫）
    rag_format_data = []
    for item in slang_data:
        rag_item = {
            "keyword": item["keyword"],
            "logic_tuple": item.get("logic_tuple", ""),
            "bias": item["bias"],
            "metadata": {
                "category": item.get("category", "其他"),
                "frequency": item.get("frequency", "中"),
                "source": "NewsAI",
                "date": item["date"],
                "explanation": item.get("explanation", ""),
                "type": "ephemeral_knowledge"  # 標記為短暫知識
            }
        }
        rag_format_data.append(rag_item)

    rag_file = OUTPUT_DIR / f"daily_slang_rag_{target_date}.json"
    with open(rag_file, 'w', encoding='utf-8') as f:
        json.dump(rag_format_data, f, ensure_ascii=False, indent=2)

    print(f"✅ 已儲存 {len(slang_data)} 個黑話到 {json_file}")
    print(f"✅ 已儲存 RAG 格式到 {rag_file}")

def generate_daily_slang_report(slang_data: List[Dict[str, Any]], target_date: str):
    """生成每日黑話報告"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # 統計資訊
    total_slang = len(slang_data)
    bias_counts = {}
    category_counts = {}
    frequency_counts = {}

    for item in slang_data:
        bias = item.get('bias', 'NEUTRAL')
        category = item.get('category', '其他')
        frequency = item.get('frequency', '中')

        bias_counts[bias] = bias_counts.get(bias, 0) + 1
        category_counts[category] = category_counts.get(category, 0) + 1
        frequency_counts[frequency] = frequency_counts.get(frequency, 0) + 1

    # 生成報告
    report = f"""# 每日黑話分析報告 - {target_date}

## 📊 統計總覽
- 總黑話數量：{total_slang}
- 傾向分布：{bias_counts}
- 類別分布：{category_counts}
- 熱度分布：{frequency_counts}

## 🔍 詳細黑話列表

"""

    for i, item in enumerate(slang_data, 1):
        report += f"""### {i}. {item['keyword']}
- **邏輯元組**：{item.get('logic_tuple', 'N/A')}
- **解釋**：{item.get('explanation', 'N/A')}
- **政治傾向**：{item['bias']}
- **類別**：{item.get('category', '其他')}
- **熱度**：{item.get('frequency', '中')}

"""

    # 儲存報告
    report_file = OUTPUT_DIR / f"daily_slang_report_{target_date}.md"
    with open(report_file, 'w', encoding='utf-8') as f:
        f.write(report)

    print(f"✅ 已生成分析報告：{report_file}")

def save_daily_slang_to_chroma(slang_data: List[Dict[str, Any]], target_date: str):
    """將每日黑話儲存到 ChromaDB Daily RAG Collection"""
    try:
        # 動態 import，避免循環依賴
        import sys
        sys.path.append(str(PROJECT_ROOT / "backend" / "analytics" / "scripts"))
        from ai_model_benchmark_test import ModelTester

        # 初始化 ModelTester (不使用 RAG，只為了獲取 Chroma 接口)
        tester = ModelTester(use_rag=False, use_golden_rag=False)

        # 建立或獲取每日黑話 Collection
        client = tester.chromadb_client
        collection = client.get_or_create_collection(name="political_daily_slang")

        documents = []
        metadatas = []
        ids = []

        for item in slang_data:
            # Document 只存脫水邏輯，確保檢索精準
            logic_tuple = item.get("logic_tuple", "")
            doc = f"[DAILY_SLANG] {item['keyword']} -> {logic_tuple}"
            documents.append(doc)

            metadatas.append({
                "source": "NewsAI",
                "date": target_date,
                "explanation": item.get("explanation", ""),
                "bias": item.get("bias", "NEUTRAL"),
                "category": item.get("category", "其他"),
                "frequency": item.get("frequency", "中"),
                "type": "ephemeral_knowledge"  # 標記為短暫知識
            })

            ids.append(f"slang_{target_date}_{item['keyword']}")

        # 先刪除舊的相同日期資料（避免重複）
        try:
            collection.delete(where={"date": target_date})
        except:
            pass  # 如果沒有舊資料，忽略錯誤

        # 添加新資料
        collection.add(documents=documents, metadatas=metadatas, ids=ids)

        print(f"🚀 已將 {len(slang_data)} 條每日時事梗寫入動態 RAG 庫 (political_daily_slang)")

    except Exception as e:
        print(f"❌ 儲存到 ChromaDB 失敗: {e}")

def main_auto_daily_slang(target_date: str = None, focus_person: str = None, collect_only: bool = False):
    """主函數：自動生成每日黑話 RAG"""
    print("=" * 60)
    print("🤖 自動化每日黑話 RAG 生成器")
    print("=" * 60)

    # 設定目標日期
    if not target_date:
        target_date = datetime.now().strftime("%Y%m%d")
    print(f"🎯 分析日期：{target_date}")

    # 1. 收集資料來源
    print("\n📰 收集多源資料...")

    # NewsAPI 新聞資料
    news_content = fetch_recent_news_from_newsapi(days_back=2)
    news_status = "✅" if news_content and not news_content.startswith("NewsAPI") else "⚠️"

    # DuckDuckGo 搜尋資料
    ddg_query = f"台灣政治 徐巧芯 罷免 黑話 梗 site:ptt.cc OR site:facebook.com OR site:youtube.com"
    ddg_content = search_duckduckgo(ddg_query, max_results=15)
    ddg_status = "✅" if ddg_content and not ddg_content.startswith("DuckDuckGo") else "⚠️"

    # 合併資料來源
    combined_content = ""
    if news_content and not news_content.startswith("NewsAPI"):
        combined_content += f"=== NewsAPI 新聞資料 ===\n{news_content}\n\n"
    if ddg_content and not ddg_content.startswith("DuckDuckGo"):
        combined_content += f"=== DuckDuckGo 搜尋資料 ===\n{ddg_content}\n"

    print(f"  {news_status} NewsAPI 資料")
    print(f"  {ddg_status} DuckDuckGo 搜尋資料")

    # 2. 儲存原始資料到 JSON
    print("\n💾 儲存原始資料到 JSON...")
    raw_data = {
        "target_date": target_date,
        "collection_time": datetime.now().isoformat(),
        "data_sources": {
            "newsapi": {
                "status": "success" if news_status == "✅" else "failed",
                "content": news_content
            },
            "duckduckgo": {
                "status": "success" if ddg_status == "✅" else "failed",
                "query": ddg_query,
                "content": ddg_content
            }
        },
        "combined_content": combined_content,
        "metadata": {
            "newsapi_status": news_status,
            "duckduckgo_status": ddg_status,
            "total_content_length": len(combined_content),
            "focus_person": focus_person or "徐巧芯"
        }
    }

    # 儲存到 JSON 檔案
    output_dir = OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_json_path = output_dir / f"raw_data_{target_date}.json"

    try:
        with open(raw_json_path, 'w', encoding='utf-8') as f:
            json.dump(raw_data, f, ensure_ascii=False, indent=2)
        print(f"✅ 原始資料已儲存至: {raw_json_path}")
        print(f"   📊 總內容長度: {len(combined_content)} 字元")
    except Exception as e:
        print(f"❌ 儲存原始資料失敗: {e}")

    # 檢查是否只蒐集資料
    if collect_only:
        print("\n✅ 資料蒐集完成！(跳過 AI 分析)")
        print(f"   📁 原始資料已儲存至: {raw_json_path}")
        return

    # 3. 使用 AI 提取黑話
    print("\n🧠 使用 AI 分析黑話...")
    if not combined_content.strip():
        print("❌ 沒有可用的資料來源，無法進行分析")
        return

    slang_data = extract_daily_slang_with_ai(combined_content, target_date)

    if slang_data:
        print(f"  ✅ 成功提取 {len(slang_data)} 個黑話")

        # 4. 儲存資料
        print("\n💾 儲存 RAG 資料...")
        save_daily_slang_rag(slang_data, target_date)

        # 5. 儲存到 ChromaDB (Daily RAG Collection)
        print("\n🗄️ 儲存到 ChromaDB...")
        save_daily_slang_to_chroma(slang_data, target_date)

        # 5. 生成報告
        print("\n📊 生成分析報告...")
        generate_daily_slang_report(slang_data, target_date)

        print("🎉 每日黑話 RAG 生成完成！")
        print(f"   📁 輸出目錄：{OUTPUT_DIR}")
        print(f"   📈 黑話數量：{len(slang_data)}")

    else:
        print("❌ 未提取到任何黑話，可能資料不足或 AI 分析失敗")

    print("=" * 60)

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="自動化每日黑話 RAG 生成器")
    parser.add_argument("--date", help="指定分析日期 (YYYYMMDD)，預設為今天")
    parser.add_argument("--person", help="聚焦特定人物的黑話分析")
    parser.add_argument("--collect-only", action="store_true", help="只蒐集資料並儲存到 JSON，不進行 AI 分析")

    args = parser.parse_args()

    try:
        main_auto_daily_slang(args.date, args.person, args.collect_only)
    except KeyboardInterrupt:
        print("\n👋 用戶中斷執行")
    except Exception as e:
        print(f"❌ 程式執行錯誤: {e}")
        import traceback
        traceback.print_exc()
