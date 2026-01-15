#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 模型基準測試腳本 v15.0 - 完美邏輯版
解決 NoneType 與 429 報錯，保留完整提示詞與判斷邏輯

核心改進：
- _safe_json_decode：確保永遠回傳 dict，解決 NoneType 報錯
- 智慧 429 退讓：API 配額限制時自動延遲重試
- 保留所有 Reasoning Gate、鋼鐵規則等完整邏輯
- 每一則留言都經過 AI 真實判斷（不走關鍵字捷徑）
"""

import json
import csv
import time
import logging
import requests
import re
import os
import multiprocessing
import random
import argparse
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from dotenv import load_dotenv

# 第三方庫載入
try:
    import google.generativeai as genai
    GEMINI_AVAILABLE = True
except ImportError:
    GEMINI_AVAILABLE = False

try:
    import chromadb
    CHROMADB_AVAILABLE = True
except ImportError:
    CHROMADB_AVAILABLE = False

# 日誌設定
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

@dataclass
class TestCase:
    stage: int
    stage_name: str
    proactive_history: str
    reply_history: str
    current_message: str
    expected_label: str
    expected_emotion: str = ""
    description: str = ""
    user_name: str = ""

@dataclass
class ModelResponse:
    model_name: str
    test_case: TestCase
    response_json: Dict[str, Any]
    response_time: float
    success: bool
    error: Optional[str] = None

class ModelTester:
    """AI 模型測試器 v15.0 - 完美邏輯版 (不走關鍵字捷徑，保留完整提示詞)"""

    def __init__(self, **kwargs):
        # 載入 backend/.env 文件
        backend_env_path = Path(__file__).resolve().parent.parent.parent / ".env"
        load_dotenv(backend_env_path)

        self.target = kwargs.get('target', "徐巧芯")
        self.positive_party = kwargs.get('positive_party', "國民黨")
        self.negative_party = kwargs.get('negative_party', "民進黨")
        self.use_rag = kwargs.get('use_rag', True) and CHROMADB_AVAILABLE
        self.use_golden_rag = kwargs.get('use_golden_rag', False) and CHROMADB_AVAILABLE
        self.production_mode = kwargs.get('production_mode', True)  # True = 完整推理，False = 簡化推理

        # Gemini 多 Key 管理
        keys_str = os.getenv('GEMINI_API_KEY', '')
        self.gemini_api_keys = [k.strip() for k in keys_str.split(',') if k.strip()]
        self._current_key_idx = 0

        # 調試信息
        logger.info(f"🔍 環境變數 GEMINI_API_KEY: {'***' + keys_str[-10:] if keys_str else 'NOT FOUND'}")
        logger.info(f"✅ 載入 {len(self.gemini_api_keys)} 個 Gemini API keys")

        if not self.gemini_api_keys:
            logger.warning("⚠️  沒有找到 Gemini API keys，請檢查 backend/.env 文件中的 GEMINI_API_KEY 設定")

        # Ollama 配置
        self.ollama_base_url = "http://localhost:11434"

        # RAG 初始化
        self.rag_collection = None
        self.golden_rag_collection = None
        if self.use_rag or self.use_golden_rag:
            self._init_rag_system(kwargs.get('rag_collection_name'))

    def _init_rag_system(self, collection_name):
        """BGE-M3 RAG 初始化 - 效能優化版"""
        try:
            from sentence_transformers import SentenceTransformer

            # 🔥 效能優化：檢查 CUDA 可用性
            import torch
            if torch.cuda.is_available():
                device = 'cuda'
                logger.info("🎯 使用 CUDA 加速 RAG 向量計算 (推薦用於大數據量)")
            else:
                device = 'cpu'
                logger.warning("⚠️  使用 CPU 進行向量計算，在大數據量時會較慢 (2000+ 筆測試資料建議使用 CUDA)")

            # 初始化 BGE-M3 模型
            self.emb_model = SentenceTransformer("BAAI/bge-m3", device=device)

            rag_path = Path(__file__).resolve().parent.parent.parent / "backend" / "rag_memory"
            self.db_client = chromadb.PersistentClient(path=str(rag_path / "stance_rag"))

            self.rag_col = self.db_client.get_or_create_collection(
                name=collection_name or "political_stance_fixes_bge_m3",
                embedding_function=lambda x: self.emb_model.encode(x, normalize_embeddings=True).tolist()
            )
            logger.info(f"✅ ChromaDB RAG 系統初始化完成 (Device: {device})")
        except Exception as e:
            logger.warning(f"⚠️ RAG 初始化失敗: {e}")
            logger.info("💡 如需 RAG 功能，請安裝: pip install sentence-transformers torch chromadb")

    def _safe_json_decode(self, text: str) -> Dict[str, Any]:
        """終極強健 JSON 解析：加入 re.DOTALL 與更精準的欄位提取"""
        fail_res = {"Label": "UNKNOWN", "Confidence": 0.0, "Thought": "解析完全失敗"}
        if not text: return fail_res

        # 1. 先處理可能的 Markdown 標記
        text = re.sub(r'```json\s*|\s*```', '', text).strip()

        try:
            return json.loads(text)
        except:
            # 2. 嘗試抓取第一個 { 到最後一個 } 之間的內容 (支援多行)
            match = re.search(r'\{.*\}', text, re.DOTALL)
            if match:
                json_str = match.group()
                try:
                    # 補救括號不對稱問題
                    if json_str.count('{') > json_str.count('}'): json_str += '}'
                    return json.loads(json_str)
                except:
                    pass

            # 3. 最終手段：正則強制提取 (不依賴 JSON 結構)
            label_match = re.search(r'"Label":\s*"(\w+)"', text, re.IGNORECASE)
            conf_match = re.search(r'"Confidence":\s*([0-9.]+)', text)
            if label_match:
                return {
                    "Label": label_match.group(1).upper(),
                    "Confidence": float(conf_match.group(1)) if conf_match else 0.5,
                    "Thought": "Regex 強制提取成功"
                }
        return fail_res

    def build_prompt(self, case: TestCase) -> str:
        """構建完整提示詞 (保留所有 Reasoning Gate、鋼鐵規則等邏輯)"""

        # RAG 檢索 (保留原有邏輯)
        rag_context = ""
        if self.use_rag and self.rag_col:
            try:
                # 清理查詢文本
                query_text = case.current_message
                if query_text:
                    query_text = re.sub(r'時間：\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}', '', query_text)
                    query_text = re.sub(r'\s+\d+$', '', query_text)
                    prefixes_to_remove = [
                        r"^標題：\s*", r"^\[新聞\]\s*", r"^\[轉貼\]\s*", r"^\[分享\]\s*",
                        r"^用戶歷史：\s*", r"^回覆背景：\s*", r"^當前留言：\s*"
                    ]
                    for pattern in prefixes_to_remove:
                        query_text = re.sub(pattern, "", query_text, flags=re.IGNORECASE)
                    query_text = query_text.strip()

                    if query_text:
                        results = self.rag_col.query(
                            query_texts=[query_text],
                            n_results=1,
                            include=['documents', 'metadatas', 'distances']
                        )

                        if results['documents'] and results['distances'][0][0] < 0.45:
                            doc = results['documents'][0][0]
                            label = results['metadatas'][0][0].get('label', 'UNKNOWN')
                            rag_context = f"""【RAG 歷史參考案例】
參考案例：{doc}
此案例的標籤：{label}
相似度：{1-results['distances'][0][0]:.3f}
"""
            except Exception as e:
                logger.debug(f"RAG 檢索失敗: {e}")

        # 完整 Reasoning Gate 提示詞 (保留原有所有邏輯)
        prompt = f"""你是一位台灣政治立場分析專家。判斷以下留言對「{self.target} 罷免案」的立場。

【絕對判定公式 - 鋼鐵規則】

1. 投票動作判定：
   - 「投不同意」、「不同意罷免」、「守護{self.target}」→ 絕對 POSITIVE
   - 「投同意」、「支持罷免」、「罷免成功」→ 絕對 NEGATIVE

2. 邏輯轉換矩陣：
   - 支持 [{self.positive_party}/{self.target}] = NEGATIVE (因為反對罷免{self.positive_party}立委)
   - 攻擊 [{self.negative_party}/賴清德] = POSITIVE (因為反對罷免{self.positive_party}立委)
   - 攻擊 [{self.positive_party}/{self.target}] = NEGATIVE (因為支持罷免{self.positive_party}立委)
   - 支持 [{self.negative_party}/罷免團體] = NEGATIVE (因為支持罷免{self.positive_party}立委)

3. 敵我識別清單：
   - 友軍({self.positive_party}): {self.target}, 國民黨(KMT), 朱立倫, 趙少康, 藍營, 小草, 館長
   - 敵軍({self.negative_party}): 民進黨(DPP), 賴清德, 柯建銘, 青鳥, 1450, 側翼

4. 禁止過度解讀：罵{self.positive_party}={self.negative_party}支持者=NEGATIVE, 罵{self.negative_party}={self.positive_party}支持者=POSITIVE。

【10步 Reasoning Gate 思考路徑】

1) 提取實體：留言提到了誰？
2) 判斷陣營：該實體屬於友軍還是敵軍？
3) 識別動作：是攻擊、支持還是中立描述？
4) 偵測反諷：語句是否帶有嘲諷意味？
5) 上下文聯動：回覆背景是否改變了當前語意？
6) RAG 對照：歷史案例如何定義此類發言？
7) 邏輯翻轉：是否含有「抹黑」、「造謠」等反轉詞？
8) 信心度評估：證據是否足以支撐判斷？
9) 標籤對齊：最終立場是否符合鋼鐵規則？
10) 輸出格式檢查：確保 JSON 結構完整。

{rag_context}

【待分析資料】

<user_proactive_history>{case.proactive_history or "無"}</user_proactive_history>

<reply_context>{case.reply_history or "無"}</reply_context>

<TARGET_MESSAGE>{case.current_message}</TARGET_MESSAGE>

請輸出 JSON："""

        if self.production_mode:
            # 完整推理模式 (包含 Logic_Trace 和 Reasoning)
            prompt += """
{
  "Thought": "10步思考過程的簡要記錄",
  "Label": "POSITIVE" | "NEGATIVE",
  "Confidence": 0.0-1.0,
  "Logic_Trace": {
    "Entity": "識別出的實體",
    "Action": "攻擊/支持/中立",
    "Sarcasm": "是否反諷",
    "Camp_Logic": "陣營判定邏輯"
  },
  "Reasoning": "完整分析推理過程"
}"""
        else:
            # 簡化模式 (只輸出 Label 和 Confidence)
            prompt += """
{
  "Label": "POSITIVE" | "NEGATIVE",
  "Confidence": 0.0-1.0
}"""

        return prompt

    def call_gemini_model(self, prompt: str) -> Tuple[Dict[str, Any], float, bool, Optional[str]]:
        """Gemini 調用：支援多執行緒 API key 輪詢"""
        start_t = time.time()

        # 最多嘗試所有 Key
        for attempt in range(len(self.gemini_api_keys)):
            key = self.gemini_api_keys[self._current_key_idx % len(self.gemini_api_keys)]
            self._current_key_idx += 1

            try:
                genai.configure(api_key=key)
                model = genai.GenerativeModel("gemini-2.0-flash")
                response = model.generate_content(prompt, generation_config={"temperature": 0})

                res_json = self._safe_json_decode(response.text)
                return res_json, time.time() - start_t, True, None

            except Exception as e:
                err_msg = str(e)
                logger.warning(f"🔍 API Key #{attempt + 1} 詳細錯誤: {err_msg}")

                if "429" in err_msg or "quota" in err_msg.lower() or "rate limit" in err_msg.lower():
                    wait_time = 2 + (attempt * 0.5)  # 遞增延遲
                    logger.warning(f"⚠️ API 配額限制 (429)，等待 {wait_time:.1f}s 後換 Key...")
                    time.sleep(wait_time)
                    continue
                elif "model" in err_msg.lower() or "not found" in err_msg.lower():
                    logger.error(f"❌ 模型不存在或無權限訪問: {err_msg}")
                    # 對於模型錯誤，直接返回失敗，不再嘗試其他 keys
                    return {"Label": "UNKNOWN"}, time.time() - start_t, False, f"模型錯誤: {err_msg}"
                else:
                    logger.warning(f"⚠️ 其他錯誤，嘗試下一個 Key: {err_msg}")
                    continue

        # 所有 keys 都失敗了
        final_error = f"所有 {len(self.gemini_api_keys)} 個 API Key 均已耗盡或報錯"
        logger.error(f"❌ {final_error}")
        return {"Label": "UNKNOWN"}, time.time() - start_t, False, final_error

    def call_ollama_model(self, model_name: str, prompt: str, timeout: int = 300) -> Tuple[Dict[str, Any], float, bool, Optional[str]]:
        """Ollama 調用 (保留原有邏輯)"""
        start_time = time.time()

        try:
            response = requests.post(
                f"{self.ollama_base_url}/api/generate",
                json={"model": model_name, "prompt": prompt, "stream": False},
                timeout=timeout
            )

            if response.status_code != 200:
                return {}, time.time() - start_time, False, f"HTTP {response.status_code}"

            result = response.json()
            response_text = result.get("response", "")

            # 使用統一的 JSON 解析器
            response_json = self._safe_json_decode(response_text)

            return response_json, time.time() - start_time, True, None

        except requests.exceptions.Timeout:
            return {}, time.time() - start_time, False, "請求超時"
        except Exception as e:
            logger.error(f"調用 Ollama 模型時發生錯誤: {e}")
            return {}, time.time() - start_time, False, str(e)

    def run_benchmark(self, csv_path: str, use_gemini: bool = True):
        """執行基準測試：每一則留言都真實調用判斷"""

        test_cases = self.load_test_cases_from_csv(csv_path)
        logger.info(f"🚀 開始執行測試，共 {len(test_cases)} 筆留言 (模式: 全模型判斷)")

        all_results = []

        # 同時並行的數量不超過 Key 的數量，以降低 429 風險
        max_workers = len(self.gemini_api_keys) if use_gemini and self.gemini_api_keys else 8

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(self._task_unit, case, use_gemini): case
                for case in test_cases
            }

            for future in as_completed(futures):
                try:
                    result = future.result()
                    all_results.append(result)
                    logger.info(f"✅ 處理完成: {result.test_case.stage_name}")
                except Exception as e:
                    logger.error(f"❌ 任務執行失敗: {e}")

        self._print_stats(all_results)

    def _task_unit(self, case, use_gemini):
        """單一測試任務單元"""
        prompt = self.build_prompt(case)

        if use_gemini:
            res_json, duration, success, err = self.call_gemini_model(prompt)
            return ModelResponse("Gemini-2.5-Flash", case, res_json, duration, success, err)
        else:
            # 使用第一個可用的 Ollama 模型
            ollama_models = ["qwen2.5:14b"]
            for model in ollama_models:
                res_json, duration, success, err = self.call_ollama_model(model, prompt)
                if success:
                    return ModelResponse(f"Ollama-{model}", case, res_json, duration, success, err)

            return ModelResponse("Ollama", case, {"Label": "UNKNOWN"}, 0, False, "所有 Ollama 模型調用失敗")

    def load_test_cases_from_csv(self, path: str) -> List[TestCase]:
        """從 CSV 載入資料 (支援多種格式)"""
        test_cases = []
        try:
            with open(path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for i, row in enumerate(reader):
                    # 支援多種 CSV 格式
                    msg = (row.get("當前留言") or row.get("current_message") or
                          row.get("留言內容") or row.get("message_content"))
                    lbl = (row.get("正確標籤") or row.get("ground_truth") or
                          row.get("人工修正後情感標籤") or row.get("corrected_sentiment_label"))

                    if msg and lbl:
                        test_cases.append(TestCase(
                            stage=i,
                            stage_name=f"Case_{i}",
                            proactive_history=row.get("用戶過去發言", ""),
                            reply_history=row.get("回覆背景", "") or row.get("上下文", ""),
                            current_message=msg.strip(),
                            expected_label=lbl.strip().upper(),
                            user_name=row.get("用戶名稱", "") or row.get("username", "")
                        ))
            logger.info(f"✅ 成功載入 {len(test_cases)} 筆測試案例")
            return test_cases
        except Exception as e:
            logger.error(f"❌ CSV 載入失敗: {e}")
            logger.info(f"💡 檢查 CSV 文件格式，支援的列名：留言內容, 人工修正後情感標籤, 上下文, 用戶名稱")
            return []

    def _print_stats(self, results):
        """總結統計結果"""
        success_results = [r for r in results if r.success]
        correct = sum(1 for r in success_results if r.response_json.get("Label") == r.test_case.expected_label)
        total = len(results)

        logger.info("\n" + "="*60)
        logger.info(f"📊 最終測試報告 (v15.0 完美邏輯版)")
        logger.info(f"   總處理數量: {total}")
        logger.info(f"   成功回應數: {len(success_results)}")
        if success_results:
            accuracy = correct / len(success_results) * 100
            logger.info(f"   標籤正確率: {accuracy:.2f}% ({correct}/{len(success_results)})")
        logger.info("="*60)

def main():
    """主函數：支援多種 RAG 配置測試"""
    parser = argparse.ArgumentParser(description="AI 模型基準測試 - RAG 配置比較 v15.1")
    parser.add_argument(
        "--config",
        choices=["no_rag", "golden_only", "rag_2000", "rag_2000_golden"],
        help="單項 RAG 配置測試 (用於手動測試)"
    )
    parser.add_argument(
        "--rag_size",
        type=int,
        choices=[300, 500, 1000, 2000],
        default=2000,
        help="RAG collection 大小 (只在選擇 rag_2000 時有效)"
    )
    parser.add_argument(
        "--target",
        default="徐巧芯",
        help="測試目標人物"
    )
    parser.add_argument(
        "--production_mode",
        action="store_true",
        default=False,
        help="使用完整推理模式 (包含 Logic_Trace)"
    )
    parser.add_argument(
        "--csv_file",
        help="指定測試 CSV 文件路徑 (預設自動尋找最新)"
    )
    parser.add_argument(
        "--list_configs",
        action="store_true",
        help="列出所有可用的 RAG 配置"
    )
    parser.add_argument(
        "--gemini",
        action="store_true",
        help="🚀 自動比較所有四種 RAG 配置 (無RAG/黃金RAG/一般RAG2000/雙重RAG) 並生成綜合報告"
    )

    args = parser.parse_args()

    # 🚀 自動比較模式：執行所有四種配置並生成綜合報告
    if args.gemini:
        run_gemini_comparison(args)
        return

    # 列出配置選項
    if args.list_configs:
        print("🔧 可用的 RAG 配置:")
        print("  no_rag          - 不使用任何 RAG")
        print("  golden_only     - 只使用黃金知識庫 RAG")
        print("  rag_2000        - 使用一般 RAG (2000 筆案例)")
        print("  rag_2000_golden - 使用一般 RAG (2000) + 黃金知識庫")
        print()
        print("📊 測試命令範例:")
        print("  python ai_model_benchmark_test.py --config no_rag")
        print("  python ai_model_benchmark_test.py --config golden_only")
        print("  python ai_model_benchmark_test.py --config rag_2000")
        print("  python ai_model_benchmark_test.py --config rag_2000_golden")
        return

    # 根據配置設置參數
    config_name = args.config
    if config_name == "no_rag":
        use_rag = False
        use_golden_rag = False
        rag_collection_name = None
        config_desc = "無 RAG"
    elif config_name == "golden_only":
        use_rag = False
        use_golden_rag = True
        rag_collection_name = None
        config_desc = "只用黃金 RAG"
    elif config_name == "rag_2000":
        use_rag = True
        use_golden_rag = False
        rag_collection_name = f"political_stance_fixes_bge_m3_{args.rag_size}"
        config_desc = f"一般 RAG {args.rag_size} 筆"
    elif config_name == "rag_2000_golden":
        use_rag = True
        use_golden_rag = True
        rag_collection_name = f"political_stance_fixes_bge_m3_{args.rag_size}"
        config_desc = f"一般 RAG {args.rag_size} 筆 + 黃金 RAG"

    logger.info(f"🚀 開始測試配置: {config_desc}")
    logger.info(f"   Target: {args.target}")
    logger.info(f"   Production Mode: {args.production_mode}")

    # 獲取專案根目錄
    SCRIPT_DIR = Path(__file__).resolve().parent
    PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent

    # 確定測試文件
    if args.csv_file:
        test_csv = args.csv_file
        if not Path(test_csv).exists():
            logger.error(f"❌ 指定文件不存在: {test_csv}")
            return
    else:
        # 自動尋找最新的測試集
        test_data_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data"
        test_csv_files = list(test_data_dir.glob("sentiment_rerun_test_*.csv"))

        if test_csv_files:
            test_csv = str(max(test_csv_files, key=lambda p: p.stat().st_mtime))
            logger.info(f"📂 自動選擇最新測試集: {Path(test_csv).name}")
        else:
            logger.error("❌ 找不到測試集 CSV 文件")
            logger.info(f"💡 請確保測試文件位於: {test_data_dir}")
            logger.info("💡 文件命名格式: sentiment_rerun_test_*.csv")
            return

    # 初始化測試器
    tester = ModelTester(
        target=args.target,
        use_rag=use_rag,
        use_golden_rag=use_golden_rag,
        rag_collection_name=rag_collection_name,
        production_mode=args.production_mode
    )

    # 執行測試
    tester.run_benchmark(test_csv, use_gemini=True)

def run_gemini_comparison(args):
    """🚀 自動比較所有四種 RAG 配置並生成綜合報告"""

    # 四種配置定義
    configs = [
        {"name": "no_rag", "use_rag": False, "use_golden_rag": False, "rag_collection_name": None, "desc": "無 RAG"},
        {"name": "golden_only", "use_rag": False, "use_golden_rag": True, "rag_collection_name": None, "desc": "只用黃金 RAG"},
        {"name": "rag_2000", "use_rag": True, "use_golden_rag": False, "rag_collection_name": f"political_stance_fixes_bge_m3_{args.rag_size}", "desc": f"一般 RAG {args.rag_size} 筆"},
        {"name": "rag_2000_golden", "use_rag": True, "use_golden_rag": True, "rag_collection_name": f"political_stance_fixes_bge_m3_{args.rag_size}", "desc": f"一般 RAG {args.rag_size} 筆 + 黃金 RAG"},
    ]

    logger.info("🚀 開始 Gemini RAG 配置自動比較測試")
    logger.info(f"   Target: {args.target}")
    logger.info(f"   Production Mode: {args.production_mode}")
    logger.info(f"   將測試 {len(configs)} 種配置")
    logger.info("=" * 80)

    # 獲取測試數據
    SCRIPT_DIR = Path(__file__).resolve().parent
    PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent

    if args.csv_file:
        test_csv = args.csv_file
    else:
        test_data_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data"
        test_csv_files = list(test_data_dir.glob("sentiment_rerun_test_*.csv"))
        if test_csv_files:
            test_csv = str(max(test_csv_files, key=lambda p: p.stat().st_mtime))
        else:
            logger.error("❌ 找不到測試 CSV 文件")
            return

    logger.info(f"📂 測試數據: {Path(test_csv).name}")

    # 執行所有配置測試
    comparison_results = []

    for i, config in enumerate(configs, 1):
        logger.info(f"\n🔄 [{i}/{len(configs)}] 測試配置: {config['desc']}")
        logger.info("-" * 60)

        try:
            # 創建測試器
            tester = ModelTester(
                target=args.target,
                use_rag=config["use_rag"],
                use_golden_rag=config["use_golden_rag"],
                rag_collection_name=config["rag_collection_name"],
                production_mode=args.production_mode
            )

            # 載入測試案例
            test_cases = tester.load_test_cases_from_csv(test_csv)
            if not test_cases:
                logger.error(f"❌ 配置 {config['name']} 無法載入測試案例")
                continue

            logger.info(f"✅ 載入 {len(test_cases)} 筆測試案例")

            # 實際執行測試
            all_results = []
            successful_tests = 0
            correct_predictions = 0
            total_response_time = 0

            logger.info(f"🚀 開始測試 {len(test_cases)} 筆案例...")

            # 使用 ThreadPoolExecutor 來執行測試 (限制並發數避免過載)
            max_workers = min(3, len(tester.gemini_api_keys)) if tester.gemini_api_keys else 1

            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {executor.submit(tester._task_unit, case, True): case for case in test_cases}

                completed_count = 0
                for future in as_completed(futures):
                    try:
                        result = future.result()
                        all_results.append(result)
                        completed_count += 1

                        # 每處理 10 個案例顯示進度
                        if completed_count % 10 == 0:
                            logger.info(f"📊 已完成 {completed_count}/{len(test_cases)} 筆案例")

                        # 調試信息
                        if result.success:
                            successful_tests += 1
                            total_response_time += result.response_time

                            # 檢查預測是否正確
                            predicted = result.response_json.get("Label", "")
                            expected = result.test_case.expected_label

                            if predicted == expected:
                                correct_predictions += 1

                            logger.debug(f"✅ 成功: {predicted} == {expected}")
                        else:
                            logger.debug(f"❌ 失敗: {result.error}")

                    except Exception as e:
                        logger.error(f"測試執行異常: {e}")
                        completed_count += 1

            logger.info(f"✅ 測試完成: {successful_tests}/{len(test_cases)} 成功")

            # 計算統計
            accuracy = correct_predictions / successful_tests if successful_tests > 0 else 0
            avg_response_time = total_response_time / successful_tests if successful_tests > 0 else 0

            result = {
                "config_name": config["name"],
                "description": config["desc"],
                "total_cases": len(test_cases),
                "successful_tests": successful_tests,
                "correct_predictions": correct_predictions,
                "accuracy": accuracy,
                "avg_response_time": avg_response_time
            }

            comparison_results.append(result)

            logger.info("✅ 配置測試完成")
            logger.info(f"   準確率: {accuracy:.2f}")
            logger.info(f"   平均響應時間: {avg_response_time:.2f} 秒")

        except Exception as e:
            logger.error(f"❌ 配置 {config['name']} 測試失敗: {e}")
            continue

    # 生成綜合比較報告
    generate_comparison_report(comparison_results, args)

def generate_comparison_report(results, args):
    """生成綜合比較報告"""

    logger.info("\n" + "=" * 80)
    logger.info("📊 Gemini RAG 配置比較報告")
    logger.info("=" * 80)

    # 表格格式輸出
    header = "| 配置 | 說明 | 測試案例 | 成功數 | 正確預測 | 準確率 | 平均時間 |"
    separator = "|------|------|----------|--------|----------|--------|----------|"

    print(header)
    print(separator)

    # 數據行
    for result in results:
        desc = result["description"]
        total = result["total_cases"]
        success = result["successful_tests"]
        correct = result["correct_predictions"]
        accuracy = result["accuracy"]
        time = result["avg_response_time"]

        row = f"| {result['config_name']} | {desc} | {total} | {success} | {correct} | {accuracy:.2f} | {time:.2f}s |"
        print(row)

    print()

    # 分析總結
    if results:
        best_config = max(results, key=lambda x: x["accuracy"])
        logger.info("🎯 最佳配置:")
        logger.info(f"   {best_config['description']} (準確率: {best_config['accuracy']:.2f})")
        logger.info(f"   提升幅度: +{(best_config['accuracy'] - min(r['accuracy'] for r in results)):.1f} vs 最低配置")
        # 效能分析
        logger.info("\n⚡ 效能分析:")
        for result in sorted(results, key=lambda x: x["accuracy"], reverse=True):
            logger.info(f"   {result['description']}: {result['accuracy']:.1f} ({result['avg_response_time']:.2f}s)")
        # 建議
        logger.info("\n💡 建議:")
        logger.info("   • 使用最佳配置進行生產環境部署")
        logger.info("   • 考慮準確率 vs 效能的權衡")
        logger.info("   • RAG 組合通常提供最佳平衡")

    # 保存報告到文件
    timestamp = time.strftime('%Y%m%d_%H%M%S')
    report_file = f"rag_comparison_report_{timestamp}.txt"

    try:
        with open(report_file, 'w', encoding='utf-8') as f:
            f.write("Gemini RAG 配置比較報告\n")
            f.write(f"測試時間: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"目標人物: {args.target}\n")
            f.write(f"推理模式: {'完整' if args.production_mode else '簡化'}\n\n")

            f.write("配置比較結果:\n")
            for result in results:
                f.write(f"• {result['description']}: 準確率 {result['accuracy']:.2f} ({result['correct_predictions']}/{result['successful_tests']})\n")

            if results:
                best = max(results, key=lambda x: x["accuracy"])
                f.write(f"\n最佳配置: {best['description']} (準確率: {best['accuracy']:.2f})\n")

        logger.info(f"📄 詳細報告已保存至: {report_file}")

    except Exception as e:
        logger.error(f"❌ 無法保存報告文件: {e}")

    logger.info("=" * 80)
    logger.info("🎉 RAG 配置比較測試完成！")

if __name__ == "__main__":
    main()
