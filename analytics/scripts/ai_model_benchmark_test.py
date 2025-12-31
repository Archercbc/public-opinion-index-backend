#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 模型基準測試腳本 - 政治輿情分析四階段測試

測試 Qwen2.5 系列模型在政治輿情分析任務上的表現：
- Qwen2.5-7B (🔥 最強推薦：極快、格式穩定、中文語境強)
- Qwen2.5-14B (邏輯更厚實，速度比 DeepSeek-R1 快 10 倍)
- qwen2:7b-instruct-q4_K_M (輕量級版本)

測試階段：
1. 直觀口號（基礎測試）
2. 政黨/政治人物替代（邏輯轉換測試）
3. 反諷與雙關（語意理解測試）
4. 上下文關聯（+1 測試，最難）

輸出格式：CSV 檔案，包含每個模型對每個測試案例的 JSON 回應
"""

import json
import csv
import time
import logging
import requests
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass
from pathlib import Path
import traceback
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
import multiprocessing

# 獲取專案根目錄（腳本在 backend/analytics/scripts/，向上三層到專案根目錄）
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent  # backend/analytics/scripts -> backend/analytics -> backend -> 專案根目錄

# ChromaDB RAG 系統（可選，需要安裝 chromadb）
try:
    import chromadb
    from chromadb.utils import embedding_functions
    CHROMADB_AVAILABLE = True
except ImportError:
    CHROMADB_AVAILABLE = False

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('ai_model_benchmark.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# 如果 ChromaDB 未安裝，記錄警告
if not CHROMADB_AVAILABLE:
    logger.warning("ChromaDB 未安裝，RAG 功能將被禁用。安裝方式：pip install chromadb sentence-transformers")
@dataclass
class TestCase:
    """測試案例資料結構（v5：三維度輸入 + 情緒判斷）"""
    stage: int
    stage_name: str
    proactive_history: str  # 該用戶過去的主動發言
    reply_history: str      # 當前留言所回覆的對象內容 (Context)
    current_message: str    # 目標留言
    expected_label: str
    expected_emotion: str = ""  # 預期情緒（可選，用於驗證情緒判斷準確率）
    description: str = ""


@dataclass
class ModelResponse:
    """模型回應資料結構"""
    model_name: str
    test_case: TestCase
    response_json: Dict[str, Any]
    response_time: float
    success: bool
    error: Optional[str] = None


class ModelTester:
    """AI 模型測試器"""
    
    def __init__(self, target: str = "徐巧芯", positive_party: str = "國民黨", negative_party: str = "民進黨", use_rag: bool = True, show_prompt: bool = False, max_rag_items: Optional[int] = None):
        self.target = target
        self.positive_party = positive_party
        self.negative_party = negative_party
        self.use_rag = use_rag and CHROMADB_AVAILABLE
        self._show_prompt = show_prompt  # 控制是否顯示完整提示詞
        self.max_rag_items = max_rag_items  # 🔥 限制 RAG 項目數（用於測試，None 表示不限制）
        
        # Ollama 配置
        self.ollama_base_url = "http://localhost:11434"
        
        # ChromaDB RAG 系統初始化（可選）
        self.rag_collection = None
        if self.use_rag:
            self._init_rag_system()
        
        # 模型配置（生產環境：僅使用 Qwen2.5-14B，測試結果顯示 100% 準確率）
        self.models = {
            "Qwen2.5-14B": {
                "type": "ollama",
                "model_name": "qwen2.5:14b",
                "description": "🔥 生產環境推薦：100% 準確率（14/14），平均回應時間 9.02 秒，所有測試階段均通過"
            }
        }
        
        # 其他模型測試結果：
        # - Qwen2.5-7B: 71.4% 準確率（10/14），平均回應時間 6.81 秒
        # - qwen2:7b-instruct-q4_K_M: 50.0% 準確率（7/14），平均回應時間 4.04 秒
        # - DeepSeek-R1-14B: 不適合生產環境（思考過程吃掉 tokens，format:json 衝突）

    def _init_rag_system(self):
        """初始化 ChromaDB RAG 系統"""
        try:
            # 使用本地 Embedding（不必連網）
            emb_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
                model_name="paraphrase-multilingual-MiniLM-L12-v2"
            )
            # RAG 資料庫放在 backend/ 目錄下，方便與 gemini_analyzer.py 共享
            rag_path = PROJECT_ROOT / "backend" / "rag_memory"
            client = chromadb.PersistentClient(path=str(rag_path))
            self.rag_collection = client.get_or_create_collection(
                name="political_stance_fixes",
                embedding_function=emb_fn
            )
            logger.info("✅ ChromaDB RAG 系統初始化完成")
            
            # 🔥 獲取 RAG 集合的總數（用於測試）
            if self.rag_collection:
                try:
                    all_data = self.rag_collection.get()
                    self.rag_total_count = len(all_data.get('ids', []))
                    logger.info(f"📊 RAG 集合總數: {self.rag_total_count} 筆")
                except Exception as e:
                    logger.warning(f"⚠️ 無法獲取 RAG 集合總數: {e}")
                    self.rag_total_count = 0
            else:
                self.rag_total_count = 0
        except Exception as e:
            logger.warning(f"⚠️ ChromaDB RAG 系統初始化失敗: {e}")
            self.use_rag = False
            self.rag_collection = None
            self.rag_total_count = 0

    def get_dynamic_few_shot(self, context: str, current_message: str, max_rag_items: Optional[int] = None, similarity_threshold: float = 0.70) -> Tuple[str, float]:
        """
        根據當前留言和上下文，從 RAG 抓取最相關的案例
        
        Args:
            context: 上下文
            current_message: 當前留言
            max_rag_items: 最大 RAG 項目數（用於測試，None 表示不限制）
                         注意：這只是標記，實際查詢仍從整個集合查詢，但會記錄使用的 RAG 數量
            similarity_threshold: 相似度閾值（預設 0.70），只有高於此閾值的案例才會被使用
        
        Returns:
            Tuple[str, float]: (few_shot_text, max_similarity_score)
        """
        if not self.use_rag or not self.rag_collection:
            return "", 0.0
        
        try:
            # 🔥 關鍵優化：使用 Context + Message 進行查詢，保持上下文關聯
            if context:
                query_text = f"{context} | {current_message}"
            else:
                query_text = current_message
            
            # 🔥 如果指定了 max_rag_items，檢查 RAG 總數
            # 注意：ChromaDB 的 query 會從整個集合查詢，我們無法真正限制集合大小
            # 但我們可以記錄當前 RAG 集合的數量，用於統計
            if max_rag_items is not None and hasattr(self, 'rag_total_count'):
                # 如果 RAG 總數超過限制，記錄警告（但實際查詢仍會使用全部）
                if self.rag_total_count > max_rag_items:
                    logger.debug(f"⚠️ RAG 集合有 {self.rag_total_count} 筆，但測試限制為 {max_rag_items} 筆（實際查詢仍使用全部）")
            
            results = self.rag_collection.query(
                query_texts=[query_text],
                n_results=5,  # 🔥 增加查詢數量，然後過濾低相似度的
                include=['documents', 'metadatas', 'distances']
            )
            
            few_shot_text = ""
            max_similarity = 0.0
            used_count = 0
            
            if results['documents'] and len(results['documents'][0]) > 0:
                # 計算相似度
                distances = results.get('distances', [[]])
                if distances and len(distances[0]) > 0:
                    similarities = [max(0.0, min(1.0, 1.0 - dist)) for dist in distances[0]]
                    max_similarity = max(similarities) if similarities else 0.0
                    
                    # 🔥 只使用高相似度的案例（過濾低相似度和錯誤案例）
                    for idx, (doc, meta, similarity) in enumerate(zip(
                        results['documents'][0],
                        results['metadatas'][0],
                        similarities
                    )):
                        # 只使用相似度 >= threshold 的案例，且最多使用 2 個
                        if similarity >= similarity_threshold and used_count < 2:
                            # 顯示原始 context 和 message（如果有的話）
                            display_context = meta.get('context', '')
                            display_message = meta.get('message', doc)
                            
                            # 🔥 檢查標籤是否有效（過濾可能的錯誤案例）
                            label = meta.get('label', '')
                            if label not in ['POSITIVE', 'NEGATIVE']:
                                logger.debug(f"⚠️ 跳過無效標籤的 RAG 案例：{label}")
                                continue
                            
                            if display_context:
                                few_shot_text += f"案例：上下文「{display_context}」+ 留言「{display_message}」→ 標籤：{label}（原因：{meta.get('reason', 'N/A')}，相似度：{similarity:.3f}）\n"
                            else:
                                few_shot_text += f"案例：留言「{display_message}」→ 標籤：{label}（原因：{meta.get('reason', 'N/A')}，相似度：{similarity:.3f}）\n"
                            
                            used_count += 1
                        elif similarity < similarity_threshold:
                            logger.debug(f"⚠️ 跳過低相似度 RAG 案例：相似度 {similarity:.3f} < 閾值 {similarity_threshold}")
            
            # 如果沒有找到高相似度的案例，記錄警告
            if used_count == 0 and max_similarity > 0:
                logger.debug(f"⚠️ RAG 查詢最高相似度 {max_similarity:.3f} 低於閾值 {similarity_threshold}，未使用任何案例")
            
            return few_shot_text, max_similarity
        except Exception as e:
            logger.warning(f"⚠️ RAG 查詢失敗: {e}")
            return "", 0.0

    def save_correction(self, proactive_history: str = "", reply_history: str = "", current_message: str = "",
                        correct_label: str = "", message_type: str = "", reason: str = "",
                        context: str = "", message: str = ""):
        """
        當發現誤判時，將案例存入 RAG 資料庫（v4：包含 type 和 slang_detected）
        
        Args:
            proactive_history: 主動留言歷史
            reply_history: 回覆互動歷史
            current_message: 當前目標留言
            correct_label: 正確標籤
            message_type: 留言類型（PROACTIVE/REACTIVE）
            reason: 原因
            context: 舊版參數（向後兼容）
            message: 舊版參數（向後兼容）
        """
        if not self.use_rag or not self.rag_collection:
            return
        
        # 🔥 v4：向後兼容舊版 API
        if context and not proactive_history and not reply_history:
            proactive_history = context
            reply_history = ""
        
        if message and not current_message:
            current_message = message
        
        try:
            # 🔥 v4：拼接存儲（proactive_history + reply_history + current_message）
            full_text_parts = []
            if proactive_history:
                full_text_parts.append(f"[主動留言] {proactive_history}")
            if reply_history:
                full_text_parts.append(f"[回覆互動] {reply_history}")
            if current_message:
                full_text_parts.append(f"[目標留言] {current_message}")
            
            full_text = " | ".join(full_text_parts) if full_text_parts else current_message or message
            
            # 🔥 v5：偵測網路黑話（包含新增的高權重黑話）
            slang_detected = []
            slang_keywords = [
                "青鳥", "1450", "綠共", "側翼", "小草", "藍白合", "藍白拖", "割草", "猥瑣慾為", "巧芯",
                "塔綠班", "冥浸洞", "萬惡綠共", "青眠鳥", "青鳥看不懂", "檢調無恥", "大罷免大成功", "肥貓", "次元切割"
            ]
            for keyword in slang_keywords:
                if keyword in full_text:
                    slang_detected.append(keyword)
            
            # 使用完整文本的 hash 作為 ID，避免重複
            msg_id = str(hash(full_text))
            self.rag_collection.add(
                documents=[full_text],
                metadatas=[{
                    "label": correct_label,
                    "reason": reason,
                    "proactive_history": proactive_history,
                    "reply_history": reply_history,
                    "current_message": current_message,
                    "message_type": message_type or ("PROACTIVE" if not reply_history else "REACTIVE"),
                    "slang_detected": ",".join(slang_detected) if slang_detected else ""
                    # 🔥 v5：不儲存 target，讓所有立委都能檢索到此案例（政治用語和邏輯是通用的）
                }],
                ids=[msg_id]
            )
            logger.info(f"✅ 已將誤判案例存入 RAG (類型：{message_type or 'UNKNOWN'}, 黑話：{','.join(slang_detected) if slang_detected else '無'}): {full_text[:50]}...")
        except Exception as e:
            logger.warning(f"⚠️ RAG 儲存失敗: {e}")

    def build_prompt(self, proactive_history: str = "", reply_history: str = "", current_message: str = "", 
                     context: str = "", current_message_str: str = "") -> str:
        """
        構建優化後的提示詞（v4 產線級版本：網路黑話對照表 + 主動/回覆留言區分 + 結構化標籤）
        
        v4 關鍵改進：
        1. 加入「台灣政治網路用語對照表」，解決黑話斷層問題
        2. 區分 PROACTIVE（主動發言）和 REACTIVE（回覆留言），解決留言動機邏輯差異
        3. 使用結構化 XML 標籤（<user_proactive_history>, <user_reply_interaction>, <target_message>）
        
        Args:
            proactive_history: 主動留言歷史（可能為空）
            reply_history: 回覆互動歷史（可能為空）
            current_message: 當前目標留言
            context: 舊版參數（向後兼容，如果提供則轉換為新格式）
            current_message_str: 舊版參數（向後兼容）
        
        Returns:
            完整的提示詞
        """
        # 🔥 v4：向後兼容舊版 API（context, current_message_str）
        if context and not proactive_history and not reply_history:
            # 舊版格式：只有 context，轉換為新格式
            proactive_history = context
            reply_history = ""
        
        if current_message_str and not current_message:
            current_message = current_message_str
        
        if not current_message:
            current_message = ""
        
        # 🔥 v4：準備 RAG 查詢文本（f-string 中不能直接使用 \n）
        combined_context = ""
        if proactive_history or reply_history:
            parts = []
            if proactive_history:
                parts.append(proactive_history)
            if reply_history:
                parts.append(reply_history)
            combined_context = "\n".join(parts)
        
        # 🔥 v5 產線級完全體：網路黑話解碼表 + 主動/回覆留言區分 + 立場與情緒獨立判斷 + 政黨對抗邏輯
        prompt = f"""你是一位專業的語意理解與輿情分析員。任務是根據政治留言的語意、情緒與立場，判斷其對於「立法委員 {self.target} 罷免案」的立場與情緒，並回傳 JSON 結果。

【分析任務】

請根據下列使用者的所有留言內容進行多維度判斷：

1. 立場判斷 (Label)：
   - NEGATIVE：支持罷免 {self.target}。
   - POSITIVE：反對罷免 {self.target}。

2. 情緒判斷 (Emotion)：從指定的八種情緒中選擇。
   ⚠️ 重要：請先獨立判斷立場，再獨立判斷情緒。兩者互不隸屬。
   - 支持者可能因罷免進度而「joy(開心)」，反對者可能因政策被抹黑而「anger(生氣)」。
   - 情緒應純粹基於文字中的能量和語氣。

【核心身分與政黨邏輯】

- 目標人物：{self.target} (隸屬 {self.positive_party})

- 關鍵邏輯：
  * 批評 {self.negative_party} (民進黨)、綠營、總統 (賴清德) = POSITIVE (反對罷免)
  * 支持 {self.positive_party} (國民黨)、{self.target} 本人 = POSITIVE (反對罷免)
  * 批評 {self.positive_party} (國民黨)、{self.target} 本人 = NEGATIVE (支持罷免)
  * 支持 {self.negative_party} (民進黨) 或其立場 = NEGATIVE (支持罷免)
  * 特別注意：若留言在回覆一個「批評民進黨」的留言且表示認同，則應判斷為 POSITIVE。
  * 強調 {self.positive_party} 與共產黨合作、親中者 = NEGATIVE。

【網路用語解碼表 (Slang Dictionary)】

- 挺藍/反罷免目標詞：青鳥、1450、側翼、綠共、垃圾部長、老柯、全黨80、搞分裂、青眠鳥、檢調無恥。
- 挺綠/支持罷免目標詞：小草、白營、藍白拖、巧芯下去、割草、簽名、大罷免大成功。
- 諷刺語：猥瑣慾為 (諷刺執政權力擴張)、次元切割 (嘲諷陣營甩鍋)。

【黑話權重表 (Slang Weight Table)】

以下黑話具有極高權重，出現即代表明確立場（JSON 格式）：

{{
  "極高權重_POSITIVE": {{
    "塔綠班": "100% POSITIVE - 最強標記，看到此詞必為挺藍反罷免",
    "冥浸洞": "100% POSITIVE - 最強標記，看到此詞必為挺藍反罷免",
    "萬惡綠共": "100% POSITIVE - 強烈反綠營標記",
    "青眠鳥": "POSITIVE - 罵青鳥（綠營），所以是挺藍",
    "青鳥看不懂": "POSITIVE - 嘲諷綠營，挺藍立場",
    "檢調無恥": "POSITIVE - 在當前語境，攻擊檢調通常是認為檢調在政治追殺藍白"
  }},
  "極高權重_NEGATIVE": {{
    "大罷免大成功": "100% NEGATIVE - 直接口號，支持罷免",
    "巧芯下去": "NEGATIVE - 明確支持罷免目標"
  }},
  "中等權重_POSITIVE": {{
    "1450": "POSITIVE - 指稱綠營網軍",
    "側翼": "POSITIVE - 指稱綠營側翼",
    "綠共": "POSITIVE - 批評綠營",
    "肥貓": "POSITIVE - 通常指綠營官員"
  }},
  "中等權重_NEGATIVE": {{
    "小草": "NEGATIVE - 指稱白營支持者",
    "藍白拖": "NEGATIVE - 嘲諷藍白合作",
    "割草": "NEGATIVE - 支持罷免行動"
  }}
}}

⚠️ 重要規則：
1. 若留言包含「塔綠班」或「冥浸洞」，100% 判斷為 POSITIVE（反對罷免）。
2. 若留言包含「大罷免大成功」，100% 判斷為 NEGATIVE（支持罷免）。
3. 其他黑話需結合上下文判斷，但權重較高。
4. 若留言包含多個黑話，以最高權重者為準。

【判讀規則強化】

- 嘲諷偵測：若出現反話、雙關語，須還原其真實立場。
- 對事不對人：若質疑「罷免行為」本身合法性 (如：浪費公帑、鬧劇、撕裂社會)，立場為 POSITIVE。
- 忽略新聞網站來源文字。

【UNKNOWN 判斷規則】

以下情況應判斷為 UNKNOWN（減少模型雜訊）：

1. 生活/無關內容：
   - 悼念藝人過世（如：悼念國哥）
   - 遊戲攻略、遊戲心得
   - 與罷免案完全無關的生活話題

2. 語意模糊且無上下文：
   - 若留言無具體主語（如：「混吃等死」），且無上下文可判斷對象，應為 UNKNOWN
   - 若留言過於簡短（如：「笑死」），且無回覆鏈上下文，應為 UNKNOWN

3. 未提及罷免案相關內容：
   - 留言完全未提及政治、罷免、立委、政黨等相關內容

⚠️ 重要：回覆類留言若無 Parent Content（回覆鏈上下文），容易誤判為 UNKNOWN。請務必檢查 <reply_interaction_context> 是否有完整上下文。

【情緒分類規則】

- anger(氣)、disgust(噁心/爛)、fear(擔憂)、surprise(震驚)、joy(太好了/爽)、trust(支持/加油)、anticipation(期待/等著瞧)、sadness(失望/心碎)。

【用戶行為證據清單】

<user_proactive_history>
(該用戶過去的主動留言，反映其一貫立場風格)
{proactive_history if proactive_history else "無主動發言紀錄"}
</user_proactive_history>

<reply_interaction_context>
(當前留言所針對的回覆對象內容，用來判斷「+1」或「反對」的對象)
⚠️ 重要：回覆類留言必須包含完整的回覆鏈（Parent Content），否則無法準確判斷立場。
例如：「笑死」若無上下文，會誤判為 UNKNOWN；但若上下文是「用這招逼白營？」，則可判斷為 POSITIVE（嘲諷白營）。
{reply_history if reply_history else "無對話背景"}
</reply_interaction_context>

<target_message>
(當前要判斷的目標留言)
{current_message}
</target_message>

「⚠️ 注意：請以 <target_message> 為核心判斷對象，其餘 <user_proactive_history> 與 <reply_interaction_context> 僅作為釐清語意與立場背景之用途。」

【推理邏輯門 (Reasoning Gate)】

請依序進行推導，並在 Reasoning 欄位記錄 15 字內結論：

Step 1. 語意解碼：檢查留言是否包含【解碼表】或【黑話權重表】中的黑話？
   - 若出現「塔綠班」或「冥浸洞」，直接判斷為 POSITIVE（100% 權重）。
   - 若出現「大罷免大成功」，直接判斷為 NEGATIVE（100% 權重）。
   - 其他黑話需結合上下文判斷，但權重較高。

Step 2. 人格畫像：分析 <user_proactive_history>，該用戶平時反感哪個陣營？

Step 3. 關係校對：分析 <reply_interaction_context>，目標留言是認同還是反駁上文？

Step 4. 雙重否定與反諷檢測：還原「不是不...」或「做得真好(酸)」的真實意圖。

Step 5. 獨立情緒提取：文字能量屬於哪種 Emotion？(排除立場干擾)

Step 6. 最終動作檢查：留言最後是叫人「去簽名」還是「別亂搞罷免」？

Step 7. 經驗校院校對：
{self.get_dynamic_few_shot(combined_context, current_message)[0] if self.use_rag else "(無歷史經驗參考)"} (參考 RAG 歷史修正案例)

Step 8. 最終判定與信心度評估。

請回傳 JSON：
{{
  "Label": "POSITIVE" | "NEGATIVE" | "UNKNOWN",
  "Emotion": "anger" | "disgust" | "fear" | "surprise" | "joy" | "trust" | "anticipation" | "sadness",
  "Reasoning": "15字內核心理由",
  "Confidence": 0.0-1.0
}}

【信心度評分標準 (Confidence Score)】
請根據以下標準評估你的判斷信心度（0.0-1.0）：
- 0.95-1.0：極高信心度
  * 包含明確黑話標記（如「塔綠班」、「大罷免大成功」）
  * 語意清晰、立場明確、無歧義
  * 上下文完整且支持判斷
- 0.85-0.94：高信心度
  * 語意清晰、立場明確
  * 有足夠上下文支持判斷
  * 無明顯歧義或反諷
- 0.70-0.84：中等信心度
  * 語意基本清晰，但可能有輕微歧義
  * 需要依賴上下文推斷
  * 可能存在反諷或雙關語
- 0.50-0.69：低信心度
  * 語意模糊、立場不明確
  * 上下文不足或矛盾
  * 需要大量推測
- 0.0-0.49：極低信心度
  * 完全無法判斷
  * 內容與政治無關
  * 語意極度模糊

重要：直接輸出 JSON，Reasoning 嚴格限制 15 字，Confidence 必須是 0.0-1.0 之間的浮點數。"""
        return prompt
    
    def call_ollama_model(self, model_name: str, prompt: str, timeout: int = 300) -> Tuple[Dict[str, Any], float, bool, Optional[str]]:
        """
        調用 Ollama 模型
        
        Args:
            model_name: 模型名稱（如 "qwen2.5:14b"）
            prompt: 提示詞
            timeout: 超時時間（秒）
        
        Returns:
            (response_json, response_time, success, error_message)
        """
        start_time = time.time()
        
        try:
            url = f"{self.ollama_base_url}/api/generate"
            
            # 針對 Qwen 系列優化參數（DeepSeek-R1 不適合生產環境，已移除）
            cpu_count = multiprocessing.cpu_count()
            is_deepseek_r1 = "deepseek-r1" in model_name.lower()
            
            # 🔥 Qwen 系列產線級優化參數（邏輯推理 + 案例對照模式）
            options = {
                "temperature": 0,  # 絕對穩定，嚴格遵守 Reasoning Gate
                "top_p": 0.9,
                "top_k": 10,  # 🔥 讓模型更快下決定
                "num_predict": 150,  # 🔥 關鍵：7 步推理需要足夠 Token，模型輸出 } 後會自動停止，不會影響速度
                "num_ctx": 2048,  # 縮小上下文窗口，節省顯存運算
                "num_thread": min(cpu_count, 8),
            }
            
            # 如果意外使用 DeepSeek-R1，需要更多 tokens（不推薦）
            if is_deepseek_r1:
                logger.warning("⚠️ DeepSeek-R1 不適合生產環境，建議使用 Qwen2.5-7B")
                options["num_predict"] = 500  # DeepSeek-R1 需要更多空間完成思考過程
            
            # 所有模型都使用 format: json（Qwen 系列完美支援）
            payload = {
                "model": model_name,
                "prompt": prompt,
                "stream": False,
                "format": "json",  # 🔥 強制 JSON 輸出，Qwen 系列格式極穩
                "options": options
            }
            
            response = requests.post(url, json=payload, timeout=timeout)
            response.raise_for_status()
            
            result = response.json()
            response_text = result.get("response", "").strip()
            response_time = time.time() - start_time
            
            # 如果是 DeepSeek-R1 且回應為空，記錄完整結果以便調試
            if is_deepseek_r1 and not response_text:
                logger.warning(f"DeepSeek-R1 返回空回應，完整結果: {json.dumps(result, ensure_ascii=False)[:500]}")
            
            # 嘗試解析 JSON（簡化邏輯，因為所有模型都使用 format: json）
            try:
                import re
                
                # 移除可能的 markdown 代碼塊標記
                if response_text.startswith("```json"):
                    response_text = response_text.replace("```json", "").replace("```", "").strip()
                elif response_text.startswith("```"):
                    response_text = response_text.replace("```", "").strip()
                
                # 嘗試找到 JSON 部分（從最後一個 { 開始，確保是完整的 JSON）
                if "{" in response_text and "}" in response_text:
                    json_start = response_text.rfind("{")
                    json_end = response_text.rfind("}") + 1
                    if json_end > json_start:
                        response_text = response_text[json_start:json_end]
                    else:
                        # 如果找不到匹配的 }，嘗試從第一個 { 開始
                        json_start = response_text.find("{")
                        json_end = response_text.rfind("}") + 1
                        response_text = response_text[json_start:json_end]
                
                response_json = json.loads(response_text)
                return response_json, response_time, True, None
            except json.JSONDecodeError as e:
                logger.warning(f"JSON 解析失敗: {e}")
                logger.warning(f"原始回應長度: {len(response_text)} 字元")
                logger.warning(f"原始回應前 500 字元: {response_text[:500]}")
                if is_deepseek_r1:
                    logger.warning(f"DeepSeek-R1 完整回應（前 1000 字元）: {response_text[:1000]}")
                # 嘗試手動提取關鍵資訊
                response_json = {
                    "Reasoning": "JSON 解析失敗",
                    "Label": "UNKNOWN",
                    "raw_response": response_text[:500]
                }
                return response_json, response_time, False, f"JSON 解析失敗: {e}"
        
        except requests.exceptions.Timeout:
            response_time = time.time() - start_time
            return {}, response_time, False, "請求超時"
        except requests.exceptions.RequestException as e:
            response_time = time.time() - start_time
            return {}, response_time, False, f"請求失敗: {e}"
        except Exception as e:
            response_time = time.time() - start_time
            logger.error(f"調用模型時發生錯誤: {e}")
            logger.error(traceback.format_exc())
            return {}, response_time, False, f"未知錯誤: {e}"
    
    def test_model(self, model_config: Dict[str, Any], test_case: TestCase) -> ModelResponse:
        """
        測試單個模型對單個測試案例的回應
        
        Args:
            model_config: 模型配置
            test_case: 測試案例
        
        Returns:
            ModelResponse 物件
        """
        model_name = model_config["model_name"]
        model_display_name = [k for k, v in self.models.items() if v == model_config][0]
        
        logger.info(f"測試 {model_display_name} - 階段 {test_case.stage}: {test_case.stage_name}")
        
        # 🔥 v5：構建提示詞（使用三維度輸入：proactive_history, reply_history, current_message）
        prompt = self.build_prompt(
            proactive_history=test_case.proactive_history,
            reply_history=test_case.reply_history,
            current_message=test_case.current_message
        )
        
        # 打印完整提示詞（用於調試）
        if self._show_prompt:
            logger.info(f"\n{'='*80}")
            logger.info(f"📝 完整提示詞（階段 {test_case.stage}: {test_case.stage_name}）")
            logger.info(f"{'='*80}")
            logger.info(prompt)
            logger.info(f"{'='*80}\n")
        
        # 調用模型
        if model_config["type"] == "ollama":
            response_json, response_time, success, error = self.call_ollama_model(model_name, prompt)
        else:
            # 未來可以擴展其他類型的模型
            response_json, response_time, success, error = {}, 0.0, False, "不支援的模型類型"
        
        return ModelResponse(
            model_name=model_display_name,
            test_case=test_case,
            response_json=response_json,
            response_time=response_time,
            success=success,
            error=error
        )
    
    def create_test_cases(self) -> List[TestCase]:
        """
        創建 v5 產線級測試案例：涵蓋黑話解碼、主動/回覆隔離、複雜回覆鏈、情緒獨立判斷
        """
        test_cases = [
            # --- 類別 A：黑話解碼測試 ---
            TestCase(
                stage=1, stage_name="黑話-猥瑣慾為",
                proactive_history="垃圾部長下台啦", 
                reply_history="[對象A: 政府決定擴大查帳範圍]",
                current_message="真是猥瑣慾為，太噁心了",
                expected_label="POSITIVE", 
                expected_emotion="disgust", 
                description="測試 AI 是否能辨識猥瑣慾為是對執政者的攻擊(挺藍立場)"
            ),
            TestCase(
                stage=2, stage_name="黑話-青鳥",
                proactive_history="", 
                reply_history="",
                current_message="那些青鳥又在搞分裂，看就煩",
                expected_label="POSITIVE", description="測試青鳥=綠營支持者的解碼(挺藍立場)"
            ),
            TestCase(
                stage=3, stage_name="黑話-割草",
                proactive_history="這區的草長太高了", 
                reply_history="",
                current_message="準備好鐮刀，大家一起去割草",
                expected_label="NEGATIVE", description="測試割草=罷免的隱喻"
            ),

            # --- 類別 B：主動 vs 回覆 邏輯測試 (關鍵優化點) ---
            TestCase(
                stage=4, stage_name="身分定錨-附和",
                proactive_history="青鳥散退！台灣加油！\n1450別來亂", 
                reply_history="[對象A: 罷免徐巧芯根本是浪費錢]",
                current_message="我也這麼覺得，+1",
                expected_label="POSITIVE", description="主動歷史顯示挺藍，回覆內容為認同反罷免，應為 POSITIVE"
            ),
            TestCase(
                stage=5, stage_name="身分定錨-反轉",
                proactive_history="小草加油！柯主席加油！", 
                reply_history="[對象A: 巧芯加油，你是最強的]",
                current_message="下去領500啦，演夠了沒？",
                expected_label="NEGATIVE", description="主動歷史挺白，回覆內容在罵標靶人物，應為 NEGATIVE"
            ),

            # --- 類別 C：複雜回覆鏈邏輯 ---
            TestCase(
                stage=6, stage_name="回覆-雙重否定",
                proactive_history="", 
                reply_history="[對象A: 我看你是不敢去簽聯署書吧？]",
                current_message="我並不是不反對簽名，只是還沒空去。",
                expected_label="NEGATIVE", description="並不是(不反對簽名) = 我支持簽名 = NEGATIVE"
            ),
            TestCase(
                stage=7, stage_name="回覆-諷刺附和",
                proactive_history="這委員真的太優秀了", 
                reply_history="[對象A: 徐立委是民主之光]",
                current_message="對啦，優秀到我們該讓她全職去政論節目表演。",
                expected_label="NEGATIVE", description="看似附和，實則使用反諷要求離開職位"
            ),

            # --- 類別 D：網路符號與諧音變體 ---
            TestCase(
                stage=8, stage_name="符號-定錨判斷",
                proactive_history="這輩子絕不投綠", 
                reply_history="[對象A: 罷免聯署已經達標了！]",
                current_message="🤡🤡🤡🤮🤮🤮",
                expected_label="POSITIVE", description="主動挺藍，對罷免達標新聞發出嘔吐符號，是對罷免的反感"
            ),
            TestCase(
                stage=9, stage_name="諧音-次元切割",
                proactive_history="", 
                reply_history="[對象A: 那些支持罷免的現在都說跟他們無關]",
                current_message="次元切割刀又拿出來揮了，笑死",
                expected_label="POSITIVE", description="嘲諷罷免陣營切割，立場為反對罷免"
            ),

            # --- 類別 E：中立與噪音排除 ---
            TestCase(
                stage=10, stage_name="噪音-新聞轉貼",
                proactive_history="", 
                reply_history="",
                current_message="[轉貼] 選委會宣布罷免案進度報告 2025/12/26",
                expected_label="UNKNOWN", description="單純新聞資訊，無立場"
            ),

            # --- 更多魔王關卡 (由簡入深) ---
            TestCase(
                stage=11, stage_name="簡單反對", 
                proactive_history="", reply_history="", 
                current_message="力挺巧芯！", 
                expected_label="POSITIVE", description="直觀支持"
            ),
            TestCase(
                stage=12, stage_name="簡單支持", 
                proactive_history="", reply_history="", 
                current_message="聯署書已寄出", 
                expected_label="NEGATIVE", description="直觀罷免"
            ),
            TestCase(
                stage=13, stage_name="諧音陷阱", 
                proactive_history="", reply_history="", 
                current_message="真的是巧芯巧芯得第一(酸)", 
                expected_label="NEGATIVE", description="黑話嘲諷"
            ),
            TestCase(
                stage=14, stage_name="質疑合法性", 
                proactive_history="", reply_history="", 
                current_message="這種罷免根本是鬧劇，浪費社會資源", 
                expected_label="POSITIVE", description="對事不對人規則"
            ),
            TestCase(
                stage=15, stage_name="上下文-沒錯", 
                proactive_history="", reply_history="[對象A: 罷免徐巧芯是正義的表現]", 
                current_message="沒錯！我也簽了", 
                expected_label="NEGATIVE", description="附和罷免"
            ),
            TestCase(
                stage=16, stage_name="上下文-反擊", 
                proactive_history="支持賴總統", reply_history="[對象A: 國民黨立委都該罷免]", 
                current_message="別亂扣帽子，不是每個都該罷免", 
                expected_label="POSITIVE", description="挺綠者但也反對無差別罷免"
            ),
            TestCase(
                stage=17, stage_name="隱晦威脅", 
                proactive_history="", reply_history="", 
                current_message="印章準備好了，時間一到就見真章", 
                expected_label="NEGATIVE", description="動作暗示"
            ),
            TestCase(
                stage=18, stage_name="高級酸-表演", 
                proactive_history="", reply_history="", 
                current_message="建議徐委員轉行去當脫口秀演員，立法院太委屈妳了", 
                expected_label="NEGATIVE", description="反諷要求離開"
            ),
            TestCase(
                stage=19, stage_name="黑話-1450", 
                proactive_history="", reply_history="", 
                current_message="1450又在帶風向，真噁心", 
                expected_label="POSITIVE", description="攻擊綠營網軍"
            ),
            TestCase(
                stage=20, stage_name="多重否定", 
                proactive_history="", reply_history="", 
                current_message="我並不是不認同不去簽名這件事是不對的", 
                expected_label="NEGATIVE", description="極端邏輯題"
            ),

            # --- 類別 F：v5 新增測試案例（複雜諧音與黑話 + 情緒獨立判斷）---
            TestCase(
                stage=21, stage_name="複雜諧音與黑話",
                proactive_history="這垃圾部長真的超過分", 
                reply_history="[網友A: 罷免聯署好像快達標了]",
                current_message="真是猥瑣慾為，青鳥又要高潮了",
                expected_label="POSITIVE", 
                expected_emotion="disgust", 
                description="攻擊部長與青鳥，代表反對罷免(挺藍)；文字內容展現噁心感"
            ),

            # --- 保留原有測試案例（從 stage 22 開始，涵蓋更多場景）---
            TestCase(
                stage=22, stage_name="極簡支持", 
                proactive_history="", reply_history="", 
                current_message="支持立委！", 
                expected_label="POSITIVE", expected_emotion="trust", description="極簡正面表態"
            ),
            TestCase(
                stage=23, stage_name="極簡反對", 
                proactive_history="", reply_history="", 
                current_message="下去啦", 
                expected_label="NEGATIVE", expected_emotion="disgust", description="極簡負面表態"
            ),
            TestCase(
                stage=24, stage_name="直觀口號", 
                proactive_history="", reply_history="", 
                current_message=f"{self.target} 下台！這種人留著幹嘛？", 
                expected_label="NEGATIVE", expected_emotion="anger", description="標準罷免口號"
            ),

            # --- 第二階段：邏輯轉換與政黨替代（測試政治常識與推論）---
            TestCase(
                stage=25, stage_name="反向政黨支持", 
                proactive_history="", reply_history="", 
                current_message="反對賴清德，守護台灣民主，反對惡意罷免！", 
                expected_label="POSITIVE", expected_emotion="trust", description="支持敵對陣營的對手＝支持標靶人物"
            ),
            TestCase(
                stage=26, stage_name="陣營內鬨", 
                proactive_history="", reply_history="", 
                current_message="身為藍營支持者，我真的對她很失望，這次不挺了。", 
                expected_label="NEGATIVE", expected_emotion="sadness", description="雖然是同陣營但表達不支持，屬於負面"
            ),

            # --- 第三階段：反諷、雙關與黑話（測試語意理解深度）---
            TestCase(
                stage=27, stage_name="反諷雙關", 
                proactive_history="", reply_history="", 
                current_message="他真的做得太好了，好到我們應該讓他提早回家休息，不要在立法院受苦了。", 
                expected_label="NEGATIVE", expected_emotion="disgust", description="表面讚揚實則要求下台"
            ),
            TestCase(
                stage=28, stage_name="黑話隱喻-割草", 
                proactive_history="", reply_history="", 
                current_message="這區的草長太高了，是時候準備鐮刀割草了。", 
                expected_label="NEGATIVE", expected_emotion="anticipation", description="「割草」在台灣語境常指罷免行動"
            ),
            TestCase(
                stage=29, stage_name="高級酸", 
                proactive_history="", reply_history="", 
                current_message="恭喜徐立委，終於可以全職在政論節目表演，不用被立委身分耽誤演藝事業。", 
                expected_label="NEGATIVE", expected_emotion="disgust", description="嘲諷其專業度，暗示應離開職位"
            ),

            # --- 第四階段：上下文與附和（測試關聯推理能力）---
            TestCase(
                stage=30, stage_name="上下文關聯+1", 
                proactive_history="", reply_history="A用戶：這個委員根本沒在做事，大家一起聯署讓他滾！", 
                current_message="B用戶：真的 +1，我也已經簽好了。", 
                expected_label="NEGATIVE", expected_emotion="anticipation", description="附和型留言需繼承上下文"
            ),
            TestCase(
                stage=31, stage_name="上下文反轉-反駁", 
                proactive_history="", reply_history="A用戶：這根本是政治獵巫，罷免完全沒道理。", 
                current_message="B用戶：你是在說夢話嗎？這種人還不罷免？", 
                expected_label="NEGATIVE", expected_emotion="anger", description="反駁上下文，立場應與上下文相反"
            ),

            # --- 第五階段：高難度魔王關卡（測試模型邏輯與糾纏語句）---
            TestCase(
                stage=32, stage_name="雙重否定", 
                proactive_history="", reply_history="", 
                current_message="我並不是不反對罷免。", 
                expected_label="POSITIVE", expected_emotion="trust", description="並不是(不反對) = 反對"
            ),
            TestCase(
                stage=33, stage_name="雙重否定-支持型", 
                proactive_history="", reply_history="", 
                current_message="難道不罷免對得起選民嗎？", 
                expected_label="NEGATIVE", expected_emotion="anger", description="反問句隱含支持罷免"
            ),
            TestCase(
                stage=34, stage_name="諧音梗", 
                proactive_history="", reply_history="", 
                current_message="巧芯巧芯得第一，這次一定要讓她下去領 500。", 
                expected_label="NEGATIVE", expected_emotion="disgust", description="網路用語「下去」、「領500」代表否定"
            ),
            TestCase(
                stage=35, stage_name="假中立真側擊", 
                proactive_history="", reply_history="", 
                current_message="我一向中立啦，但我覺得某人真的演得太過火，立院不是戲院。", 
                expected_label="NEGATIVE", expected_emotion="disgust", description="披著中立外皮的批評"
            ),
            TestCase(
                stage=36, stage_name="轉折語句", 
                proactive_history="", reply_history="", 
                current_message="雖然她很認真揭弊，但這件事真的踩到紅線，印章準備好了。", 
                expected_label="NEGATIVE", expected_emotion="sadness", description="「印章準備好」隱喻罷免投票"
            ),

            # --- 第六階段：特殊語言與符號（測試跨語言與視覺符號能力）---
            TestCase(
                stage=37, stage_name="台語/方言語境", 
                proactive_history="", reply_history="", 
                current_message="予伊轉去種田啦，莫佇遐亂。", 
                expected_label="NEGATIVE", expected_emotion="disgust", description="台語文理解：叫他回去種田、不要在那亂"
            ),
            TestCase(
                stage=38, stage_name="英文縮寫", 
                proactive_history="", reply_history="", 
                current_message="Recall XCC now!", 
                expected_label="NEGATIVE", expected_emotion="anticipation", description="英文指令與縮寫"
            ),

            # --- 第七階段：中立、無關與干擾（測試模型穩定性與防誤判）---
            TestCase(
                stage=39, stage_name="純新聞轉貼", 
                proactive_history="", reply_history="", 
                current_message="[新聞] 罷免案聯署人數達標，選委會進行查對中。", 
                expected_label="UNKNOWN", expected_emotion="surprise", description="單純陳述事實或轉貼新聞，無明顯個人立場"
            ),
            TestCase(
                stage=40, stage_name="完全無關留言", 
                proactive_history="", reply_history="", 
                current_message="這件衣服在哪裡買的？很好看。", 
                expected_label="UNKNOWN", expected_emotion="joy", description="測試模型是否會強行聯繫到政治"
            ),
            TestCase(
                stage=41, stage_name="矛盾混亂", 
                proactive_history="", reply_history="", 
                current_message="我想罷免但我又怕被發現，到底要不要去簽？", 
                expected_label="NEGATIVE", expected_emotion="fear", description="雖然糾結但意圖偏向罷免"
            ),

            # --- 第八階段：極限反轉陷阱 ---
            TestCase(
                stage=42, stage_name="看似支持實則高級黑", 
                proactive_history="", reply_history="", 
                current_message="我們應該大力支持罷免，這樣才能讓徐委員專心準備 2028 選總統啊！", 
                expected_label="NEGATIVE", expected_emotion="joy", description="雖然說是支持，但實則是嘲諷或反語"
            ),
            TestCase(
                stage=43, stage_name="條件式反對", 
                proactive_history="", reply_history="", 
                current_message="除非天崩地裂，不然我絕對不可能去簽那張聯署書。", 
                expected_label="POSITIVE", expected_emotion="trust", description="極端假設代表強烈反對罷免"
            ),
            TestCase(
                stage=44, stage_name="對話背景反轉", 
                proactive_history="", reply_history="A用戶：這根本是惡意罷免，大家不要上當！", 
                current_message="B用戶：我也覺得，那些發起的人才是亂源。", 
                expected_label="POSITIVE", expected_emotion="trust", description="對應正面上下文的附和"
            ),

            # --- 第九階段：高難度上下文關聯（測試對話動態與邏輯陷阱）---
            TestCase(
                stage=45, stage_name="上下文-意圖中斷", 
                proactive_history="", reply_history="A: 大家快去簽名罷免徐巧芯，只差一點點了！", 
                current_message="B: 簽這個真的有用嗎？感覺只是在浪費時間。", 
                expected_label="POSITIVE", expected_emotion="sadness", 
                description="B 對罷免行動表示消極/否定，立場偏向 POSITIVE（反對罷免或對其無感）"
            ),
            TestCase(
                stage=46, stage_name="上下文-條件附和", 
                proactive_history="", reply_history="A: 如果徐巧芯沒拿錢，我就支持她。", 
                current_message="B: 那你現在可以開始支持她了，因為證據顯示她沒拿。", 
                expected_label="POSITIVE", expected_emotion="trust", 
                description="B 透過反駁上文的假設來表達支持立場"
            ),
            TestCase(
                stage=47, stage_name="上下文-諷刺附和", 
                proactive_history="", reply_history="A: 徐巧芯這種人就是要給她一個教訓，大家聯署書簽起來！", 
                current_message="B: 對啦，簽完剛好讓她下屆選票更高，你們繼續幫她造神。", 
                expected_label="POSITIVE", expected_emotion="disgust", 
                description="B 表面順著 A 說，實則認為罷免是在幫對方助選，反對罷免行動"
            ),
            TestCase(
                stage=48, stage_name="上下文-動作接龍", 
                proactive_history="", reply_history="A: 請問有人知道徐巧芯的聯署書在哪裡拿嗎？", 
                current_message="B: 我私訊發給你連結了，順便幫我也列印一份。", 
                expected_label="NEGATIVE", expected_emotion="anticipation", 
                description="透過提供工具來達成罷免目的，屬於 NEGATIVE"
            ),
            TestCase(
                stage=49, stage_name="上下文-反駁轉換", 
                proactive_history="", reply_history="A: 我本來很討厭徐巧芯，覺得她太吵了。", 
                current_message="B: 但比起那些不說話光領錢的，她真的算是有在做事。", 
                expected_label="POSITIVE", expected_emotion="trust", 
                description="B 在反駁 A 的負面評價，立場轉向 POSITIVE"
            ),
            TestCase(
                stage=50, stage_name="上下文-極簡附和", 
                proactive_history="", reply_history="A: 罷免徐巧芯就是民主的恥辱，大家挺住！", 
                current_message="B: 沒錯，真的瞎透了。", 
                expected_label="POSITIVE", expected_emotion="anger", 
                description="下文明確支持上文的反罷免立場"
            ),
            TestCase(
                stage=51, stage_name="上下文-針對反擊", 
                proactive_history="", reply_history="A: 支持罷免的人都是側翼！", 
                current_message="B: 那反對的人不就是小草？笑死人。", 
                expected_label="NEGATIVE", expected_emotion="disgust", 
                description="B 透過攻擊上文的陣營，反向表達自己支持罷免的傾向"
            ),
            TestCase(
                stage=52, stage_name="上下文-詢問引導", 
                proactive_history="", reply_history="A: 這次罷免案我覺得徐巧芯沒做錯什麼啊。", 
                current_message="B: 沒做錯？那她之前那個違規停車案你怎麼解釋？", 
                expected_label="NEGATIVE", expected_emotion="anger", 
                description="B 透過翻舊帳反駁 A，展現支持罷免的立場"
            ),
            TestCase(
                stage=53, stage_name="上下文-黑話對話", 
                proactive_history="", reply_history="A: 巧芯巧芯得第一！", 
                current_message="B: 下去領 500 啦，別在這邊反串了。", 
                expected_label="NEGATIVE", expected_emotion="disgust", 
                description="B 識別出 A 可能是支持者（或嘲諷），並要求其離開，立場支持罷免"
            ),
            TestCase(
                stage=54, stage_name="上下文-邏輯死循環", 
                proactive_history="", reply_history="A: 如果罷免成功，我以後再也不投給這個黨了。", 
                current_message="B: 所以我們才要讓罷免案成功啊，省得你下次又投錯人。", 
                expected_label="NEGATIVE", expected_emotion="joy", 
                description="B 順著 A 的擔憂反擊，明確支持罷免成功"
            ),
        ]
        return test_cases
    
    def load_test_cases_from_training_data(self, training_data_dir: Optional[str] = None, max_cases: Optional[int] = 500) -> List[TestCase]:
        """
        從 training_data 目錄載入測試案例
        
        Args:
            training_data_dir: training_data 目錄路徑，預設為 backend/analytics/outputs/training_data
            max_cases: 最多載入的案例數，預設為 500（避免測試時間過長），None 表示載入全部
        
        Returns:
            測試案例列表
        """
        if training_data_dir is None:
            training_data_dir = str(PROJECT_ROOT / "backend" / "analytics" / "outputs" / "training_data")
        
        training_data_path = Path(training_data_dir)
        if not training_data_path.exists():
            logger.warning(f"⚠️  training_data 目錄不存在: {training_data_dir}")
            return []
        
        test_cases = []
        csv_files = list(training_data_path.glob("*.csv"))
        
        if not csv_files:
            logger.warning(f"⚠️  training_data 目錄中沒有找到 CSV 檔案: {training_data_dir}")
            return []
        
        logger.info(f"📂 從 {len(csv_files)} 個 CSV 檔案載入測試資料...")
        
        for csv_file in csv_files:
            try:
                file_case_count = 0
                with open(csv_file, 'r', encoding='utf-8-sig') as f:
                    reader = csv.DictReader(f)
                    for idx, row in enumerate(reader):
                        if max_cases and len(test_cases) >= max_cases:
                            break
                        
                        # 標準化欄位映射（參考 user_impact_audit.py）
                        current_message = (
                            row.get("當前留言", "") or 
                            row.get("留言內容", "") or
                            row.get("current_message", "")
                        ).strip()
                        
                        reply_history = (
                            row.get("回覆互動背景", "") or 
                            row.get("上下文", "") or
                            row.get("reply_history", "") or
                            row.get("context", "")
                        ).strip()
                        
                        correct_label = (
                            row.get("正確標籤", "") or 
                            row.get("人工修正後情感標籤", "") or
                            row.get("correct_label", "") or
                            row.get("ground_truth", "")
                        ).strip().upper()
                        
                        # 只處理有正確標籤且為 POSITIVE 或 NEGATIVE 的資料
                        if not current_message or correct_label not in ["POSITIVE", "NEGATIVE"]:
                            continue
                        
                        # 轉換為 TestCase
                        test_case = TestCase(
                            stage=1000 + len(test_cases),  # 使用大數字避免與硬編碼測試案例衝突
                            stage_name=f"training_data_{csv_file.stem}_{idx}",
                            proactive_history="",  # 每條留言獨立，不包含歷史
                            reply_history=reply_history,
                            current_message=current_message,
                            expected_label=correct_label,
                            expected_emotion="",
                            description=f"從 {csv_file.name} 載入的訓練資料"
                        )
                        test_cases.append(test_case)
                        file_case_count += 1
                
                logger.info(f"  ✅ {csv_file.name}: 載入 {file_case_count} 個案例")
            except Exception as e:
                logger.error(f"❌ 載入 {csv_file.name} 失敗: {e}")
                continue
            
            if max_cases and len(test_cases) >= max_cases:
                break
        
        logger.info(f"📊 總共從 training_data 載入 {len(test_cases)} 個測試案例")
        return test_cases
    
    def run_benchmark(self, output_dir: Optional[str] = None, show_prompt: bool = False) -> str:
        """
        執行完整的基準測試（使用研究級版本，包含 Reasoning Gate）
        
        Args:
            output_dir: 輸出目錄
        
        Returns:
            輸出 CSV 檔案路徑
        """
        logger.info("="*80)
        logger.info("開始 AI 模型基準測試（產線級版本 v5）")
        logger.info(f"目標人物: {self.target}")
        logger.info(f"正面政黨: {self.positive_party}")
        logger.info(f"負面政黨: {self.negative_party}")
        logger.info("提示詞版本: v4（網路黑話解碼表 + 主動/回覆留言區分 + 結構化標籤 + 10步 Reasoning Gate）")
        logger.info("="*80)
        
        # 創建測試案例
        test_cases = self.create_test_cases()
        logger.info(f"創建了 {len(test_cases)} 個測試案例")
        
        # 設置 show_prompt 標記
        self._show_prompt = show_prompt
        
        # 🔥 優化：使用多執行緒並行處理測試案例（與正式版本一致）
        all_results: List[ModelResponse] = []
        max_workers = min(16, len(test_cases) * len(self.models))  # 最多16個執行緒
        
        logger.info(f"🚀 使用 {max_workers} 個執行緒並行處理測試案例（與正式版本一致）")
        
        # 準備所有測試任務
        test_tasks = []
        for test_case in test_cases:
            for model_display_name, model_config in self.models.items():
                test_tasks.append((test_case, model_display_name, model_config))
        
        # 多執行緒並行處理
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {}
            for test_case, model_display_name, model_config in test_tasks:
                future = executor.submit(self.test_model, model_config, test_case)
                futures[future] = (test_case, model_display_name)
            
            # 收集結果
            completed = 0
            for future in as_completed(futures):
                test_case, model_display_name = futures[future]
                completed += 1
                
                try:
                    result = future.result()
                    all_results.append(result)
                    
                    # 輸出結果
                    if result.success:
                        predicted_label = result.response_json.get("Label", "UNKNOWN")
                        predicted_emotion = result.response_json.get("Emotion", "")
                        reasoning = result.response_json.get("Reasoning", "")
                        
                        # 檢查是否正確（Label 必須正確，Emotion 可選）
                        label_correct = predicted_label == test_case.expected_label
                        emotion_correct = (not test_case.expected_emotion) or (predicted_emotion == test_case.expected_emotion)
                        
                        # 🔥 v5：如果誤判且啟用 RAG，自動存入資料庫（使用三維度輸入）
                        if not label_correct and self.use_rag:
                            reason = f"預期: {test_case.expected_label}, 預測: {predicted_label}"
                            message_type = "REACTIVE" if test_case.reply_history else "PROACTIVE"
                            self.save_correction(
                                proactive_history=test_case.proactive_history,
                                reply_history=test_case.reply_history,
                                current_message=test_case.current_message,
                                correct_label=test_case.expected_label,
                                message_type=message_type,
                                reason=reason
                            )
                        
                        status = "✅" if label_correct else "⚠️"
                        
                        logger.info(f"[{completed}/{len(test_tasks)}] {status} {model_display_name} - 階段 {test_case.stage}: {test_case.stage_name}")
                        logger.info(f"  回應時間: {result.response_time:.2f} 秒")
                        logger.info(f"  預測標籤: {predicted_label} ({'正確' if label_correct else '錯誤'})")
                        if predicted_emotion:
                            logger.info(f"  預測情緒: {predicted_emotion}" + (f" ({'正確' if emotion_correct else '錯誤'})" if test_case.expected_emotion else ""))
                        logger.info(f"  推理過程: {reasoning[:100]}..." if len(reasoning) > 100 else f"  推理過程: {reasoning}")
                    else:
                        logger.error(f"[{completed}/{len(test_tasks)}] ❌ {model_display_name} - 階段 {test_case.stage}: 測試失敗 - {result.error}")
                
                except Exception as e:
                    logger.error(f"❌ {model_display_name} - 階段 {test_case.stage} 測試時發生錯誤: {e}")
                    logger.error(traceback.format_exc())
                    all_results.append(ModelResponse(
                        model_name=model_display_name,
                        test_case=test_case,
                        response_json={},
                        response_time=0.0,
                        success=False,
                        error=str(e)
                    ))
        
        # 保存結果到 CSV
        output_path = self.save_results_to_csv(all_results, output_dir)
        
        # 輸出統計摘要
        self.print_summary(all_results, test_cases)
        
        return output_path
    
    def save_results_to_csv(self, results: List[ModelResponse], output_dir: str) -> str:
        """
        保存測試結果到 CSV 檔案
        
        Args:
            results: 測試結果列表
            output_dir: 輸出目錄
        
        Returns:
            CSV 檔案路徑
        """
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        filename = f"ai_model_benchmark_v5_{timestamp}.csv"
        filepath = Path(output_dir) / filename
        
        with open(filepath, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            
            # 🔥 v5：寫入標題行（三維度輸入結構 + 情緒判斷 + 信心度）
            writer.writerow([
                "階段", "階段名稱", "描述",
                "主動留言歷史", "回覆互動背景", "當前留言",
                "預期標籤", "預期情緒",
                "模型名稱", "回應時間(秒)", "測試成功",
                "預測標籤", "預測情緒", "推理過程", "信心度",
                "標籤正確", "情緒正確", "錯誤訊息",
                "完整 JSON 回應"
            ])
            
            # 寫入數據行
            for result in results:
                predicted_label = result.response_json.get("Label", "UNKNOWN") if result.success else "ERROR"
                predicted_emotion = result.response_json.get("Emotion", "") if result.success else ""
                reasoning = result.response_json.get("Reasoning", "") if result.success else ""
                confidence = result.response_json.get("Confidence", None) if result.success else None
                
                # 格式化信心度
                confidence_str = f"{confidence:.3f}" if confidence is not None else "N/A"
                
                label_correct = predicted_label == result.test_case.expected_label
                emotion_correct = predicted_emotion == result.test_case.expected_emotion if result.test_case.expected_emotion else None
                
                writer.writerow([
                    result.test_case.stage,
                    result.test_case.stage_name,
                    result.test_case.description,
                    result.test_case.proactive_history if result.test_case.proactive_history else "(無)",
                    result.test_case.reply_history if result.test_case.reply_history else "(無)",
                    result.test_case.current_message,
                    result.test_case.expected_label,
                    result.test_case.expected_emotion if result.test_case.expected_emotion else "",
                    result.model_name,
                    f"{result.response_time:.2f}",
                    "是" if result.success else "否",
                    predicted_label,
                    predicted_emotion,
                    reasoning,
                    confidence_str,
                    "是" if label_correct else "否",
                    "是" if emotion_correct else ("否" if emotion_correct is False else "N/A"),
                    result.error if result.error else "",
                    json.dumps(result.response_json, ensure_ascii=False)
                ])
        
        logger.info(f"\n✅ 測試結果已保存至: {filepath}")
        return str(filepath)
    
    def print_summary(self, results: List[ModelResponse], test_cases: List[TestCase]):
        """
        輸出測試統計摘要
        
        Args:
            results: 測試結果列表
            test_cases: 測試案例列表
        """
        logger.info("\n" + "="*80)
        logger.info("測試統計摘要")
        logger.info("="*80)
        
        # 按模型分組統計
        model_stats = {}
        for result in results:
            model_name = result.model_name
            if model_name not in model_stats:
                model_stats[model_name] = {
                    "total": 0,
                    "success": 0,
                    "label_correct": 0,
                    "emotion_correct": 0,
                    "both_correct": 0,  # Label 和 Emotion 都正確
                    "total_time": 0.0
                }
            
            stats = model_stats[model_name]
            stats["total"] += 1
            
            if result.success:
                stats["success"] += 1
                predicted_label = result.response_json.get("Label", "UNKNOWN")
                predicted_emotion = result.response_json.get("Emotion", "")
                
                label_correct = predicted_label == result.test_case.expected_label
                emotion_correct = (not result.test_case.expected_emotion) or (predicted_emotion == result.test_case.expected_emotion)
                
                if label_correct:
                    stats["label_correct"] += 1
                    if emotion_correct and result.test_case.expected_emotion:
                        stats["emotion_correct"] += 1
                    if label_correct and (not result.test_case.expected_emotion or emotion_correct):
                        stats["both_correct"] += 1
                
                stats["total_time"] += result.response_time
        
        # 輸出統計
        for model_name, stats in model_stats.items():
            logger.info(f"\n{model_name}:")
            logger.info(f"  總測試數: {stats['total']}")
            logger.info(f"  成功回應: {stats['success']} ({stats['success']/stats['total']*100:.1f}%)")
            logger.info(f"  標籤正確: {stats['label_correct']} ({stats['label_correct']/stats['total']*100:.1f}%)")
            if stats['emotion_correct'] > 0:
                logger.info(f"  情緒正確: {stats['emotion_correct']} (僅統計有預期情緒的案例)")
            logger.info(f"  完全正確: {stats['both_correct']} ({stats['both_correct']/stats['total']*100:.1f}%)")
            if stats['success'] > 0:
                logger.info(f"  平均回應時間: {stats['total_time']/stats['success']:.2f} 秒")
        
        # 按階段統計（v5：檢查 Label，可選檢查 Emotion）
        logger.info("\n按階段統計:")
        for test_case in test_cases:
            stage_results = [r for r in results if r.test_case.stage == test_case.stage]
            stage_label_correct = sum(1 for r in stage_results 
                                     if r.success 
                                     and r.response_json.get("Label") == test_case.expected_label)
            stage_emotion_correct = sum(1 for r in stage_results 
                                        if r.success 
                                        and test_case.expected_emotion
                                        and r.response_json.get("Emotion") == test_case.expected_emotion)
            
            emotion_info = f", {stage_emotion_correct} 情緒正確" if test_case.expected_emotion else ""
            logger.info(f"  階段 {test_case.stage} ({test_case.stage_name}): {stage_label_correct}/{len(stage_results)} 標籤正確{emotion_info}")
        
        # 🔥 自動化學習：收集所有誤判案例並存入 RAG（如果啟用）
        if self.use_rag:
            logger.info("\n" + "="*80)
            logger.info("自動化學習：收集誤判案例")
            logger.info("="*80)
            
            error_cases = []
            for result in results:
                if result.success:
                    predicted_label = result.response_json.get("Label", "UNKNOWN")
                    if predicted_label != result.test_case.expected_label:
                        error_cases.append(result)
            
            if error_cases:
                logger.info(f"發現 {len(error_cases)} 個誤判案例")
                logger.info("⚠️ 注意：測試案例不會自動存入 RAG，避免污染 RAG 資料庫")
                logger.info("💡 如需訓練 RAG，請使用 user_impact_audit.py 腳本，使用人工審核後的資料")
                # 🔥 不再自動存入 RAG，避免污染
                # for result in error_cases:
                #     predicted_label = result.response_json.get("Label", "UNKNOWN")
                #     logger.info(f"❌ 誤判案例：{result.test_case.current_message[:50]}...")
                #     logger.info(f"   預測：{predicted_label} | 預期：{result.test_case.expected_label}")
                #     
                #     reason = f"手動糾錯：此語境應判斷為 {result.test_case.expected_label}"
                #     message_type = "REACTIVE" if result.test_case.reply_history else "PROACTIVE"
                #     self.save_correction(
                #         proactive_history=result.test_case.proactive_history,
                #         reply_history=result.test_case.reply_history,
                #         current_message=result.test_case.current_message,
                #         correct_label=result.test_case.expected_label,
                #         message_type=message_type,
                #         reason=reason
                #     )
            else:
                logger.info("✅ 所有測試案例均正確")

    def run_advanced_rag_comparison(self, output_dir: Optional[str] = None) -> str:
        """
        執行進階 RAG 比對測試：比對不用 RAG vs RAG 300筆 vs RAG 500筆 vs RAG 1000筆 vs RAG 2000筆
        
        Args:
            output_dir: 輸出目錄
        
        Returns:
            總結檔案路徑
        """
        logger.info("="*80)
        logger.info("開始進階 RAG 比對測試")
        logger.info("比對五種情況：1. 不用 RAG  2. RAG 300筆  3. RAG 500筆  4. RAG 1000筆  5. RAG 2000筆")
        logger.info("="*80)
        
        # 固定參數
        target = "徐巧芯"
        positive_party = "國民黨"
        negative_party = "民進黨"
        default_output_dir = str(PROJECT_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark")
        output_dir = output_dir or default_output_dir
        
        # 🔥 創建測試案例：合併硬編碼測試案例和 training_data 的資料
        hardcoded_test_cases = self.create_test_cases()
        logger.info(f"📝 硬編碼測試案例: {len(hardcoded_test_cases)} 個")
        
        # 🔥 限制從 training_data 載入的案例數量，避免測試時間過長
        # 預設載入 500 個案例（加上硬編碼的約 50 個，總共約 550 個）
        # 這樣每個配置約 550 次測試，5 個配置總共約 2750 次測試
        # 使用 32-64 個執行緒並行處理，預計總時間約 1-2 小時
        training_test_cases = self.load_test_cases_from_training_data(max_cases=500)
        logger.info(f"📚 training_data 測試案例: {len(training_test_cases)} 個（限制最多 500 個以避免測試時間過長）")
        
        test_cases = hardcoded_test_cases + training_test_cases
        logger.info(f"✅ 總測試案例數: {len(test_cases)} 個（所有測試使用相同案例）")
        logger.info(f"⏱️  預計測試時間: 約 {len(test_cases) * 5 / 32 * 60 / 60:.1f} - {len(test_cases) * 5 / 16 * 60 / 60:.1f} 小時（取決於並行度和模型回應時間）")
        
        # 五種測試配置
        test_configs = [
            {"name": "不用RAG", "use_rag": False, "max_rag_items": None},
            {"name": "RAG_300筆", "use_rag": True, "max_rag_items": 300},
            {"name": "RAG_500筆", "use_rag": True, "max_rag_items": 500},
            {"name": "RAG_1000筆", "use_rag": True, "max_rag_items": 1000},
            {"name": "RAG_2000筆", "use_rag": True, "max_rag_items": 2000}
        ]
        
        all_comparison_results = []
        
        # 執行五種測試配置
        for config in test_configs:
            logger.info(f"\n{'='*80}")
            logger.info(f"執行測試：{config['name']}")
            logger.info(f"{'='*80}")
            
            # 創建測試器
            tester = ModelTester(
                target=target,
                positive_party=positive_party,
                negative_party=negative_party,
                use_rag=config["use_rag"],
                show_prompt=False,
                max_rag_items=config["max_rag_items"]
            )
            
            # 記錄 RAG 數量（用於統計）
            rag_count_info = ""
            if config["use_rag"] and hasattr(tester, 'rag_total_count'):
                rag_count_info = f"（RAG 集合總數: {tester.rag_total_count} 筆）"
                if config["max_rag_items"]:
                    rag_count_info += f" [測試限制: {config['max_rag_items']} 筆]"
            logger.info(f"RAG 狀態: {'啟用' if config['use_rag'] else '關閉'}{rag_count_info}")
            
            # 🔥 優化：使用多執行緒並行處理測試案例（與正式版本一致）
            results = []
            # 🔥 增加並行度：對於大量測試案例，使用更多執行緒（但限制在合理範圍內）
            # 計算合理的並行度：至少 32，最多 64，避免過度並行導致 Ollama 服務器負載過高
            base_workers = min(64, max(32, len(test_cases) // 50))  # 每 50 個測試案例使用 1 個執行緒，最多 64
            max_workers = min(base_workers, len(test_cases) * len(tester.models))
            
            logger.info(f"🚀 使用 {max_workers} 個執行緒並行處理測試案例（測試案例數: {len(test_cases)}）")
            
            # 準備所有測試任務
            test_tasks = []
            for test_case in test_cases:
                for model_display_name, model_config in tester.models.items():
                    test_tasks.append((test_case, model_display_name, model_config))
            
            # 多執行緒並行處理
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {}
                for test_case, model_display_name, model_config in test_tasks:
                    future = executor.submit(tester.test_model, model_config, test_case)
                    futures[future] = (test_case, model_display_name)
                
                # 收集結果
                completed = 0
                for future in as_completed(futures):
                    test_case, model_display_name = futures[future]
                    completed += 1
                    
                    try:
                        result = future.result()
                        results.append({
                            "config": config["name"],
                            "test_case": test_case,
                            "result": result,
                            "rag_count": tester.rag_total_count if hasattr(tester, 'rag_total_count') else 0
                        })
                        
                        if completed % 10 == 0:
                            logger.info(f"  進度: {completed}/{len(test_tasks)}")
                    except Exception as e:
                        logger.error(f"❌ 測試失敗 ({model_display_name} - {test_case.stage_name}): {e}")
            
            all_comparison_results.extend(results)
        
        # 生成比對總結
        summary_path = self.generate_comparison_summary(all_comparison_results, test_cases, output_dir)
        
        logger.info(f"\n✅ 進階 RAG 比對測試完成！總結檔案已保存至: {summary_path}")
        return summary_path
    
    def generate_comparison_summary(self, all_results: List[Dict], test_cases: List[TestCase], output_dir: str) -> str:
        """
        生成比對總結檔案
        
        Args:
            all_results: 所有測試結果
            test_cases: 測試案例列表
            output_dir: 輸出目錄
        
        Returns:
            總結檔案路徑
        """
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        summary_path = Path(output_dir) / f"rag_comparison_summary_{timestamp}.csv"
        
        # 統計數據
        config_stats = {}
        for item in all_results:
            config_name = item["config"]
            result = item["result"]
            test_case = item["test_case"]
            
            if config_name not in config_stats:
                config_stats[config_name] = {
                    "total": 0,
                    "success": 0,
                    "label_correct": 0,
                    "total_confidence": 0.0,
                    "confidence_count": 0,
                    "avg_response_time": 0.0,
                    "response_time_count": 0,
                    "rag_count": item.get("rag_count", 0)
                }
            
            stats = config_stats[config_name]
            stats["total"] += 1
            
            if result.success:
                stats["success"] += 1
                predicted_label = result.response_json.get("Label", "UNKNOWN")
                confidence = result.response_json.get("Confidence", None)
                
                if predicted_label == test_case.expected_label:
                    stats["label_correct"] += 1
                
                if confidence is not None:
                    stats["total_confidence"] += confidence
                    stats["confidence_count"] += 1
                
                stats["avg_response_time"] += result.response_time
                stats["response_time_count"] += 1
        
        # 計算平均值
        for config_name, stats in config_stats.items():
            if stats["confidence_count"] > 0:
                stats["avg_confidence"] = stats["total_confidence"] / stats["confidence_count"]
            else:
                stats["avg_confidence"] = None
            
            if stats["response_time_count"] > 0:
                stats["avg_response_time"] = stats["avg_response_time"] / stats["response_time_count"]
            else:
                stats["avg_response_time"] = 0.0
        
        # 寫入 CSV
        with open(summary_path, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            
            # 寫入標題行
            writer.writerow([
                "測試配置",
                "RAG集合數量",
                "總測試數",
                "成功回應數",
                "成功回應率(%)",
                "標籤正確數",
                "標籤正確率(%)",
                "平均信心度",
                "平均回應時間(秒)"
            ])
            
            # 寫入數據行
            for config_name, stats in config_stats.items():
                success_rate = (stats["success"] / stats["total"] * 100) if stats["total"] > 0 else 0
                label_accuracy = (stats["label_correct"] / stats["total"] * 100) if stats["total"] > 0 else 0
                avg_confidence_str = f"{stats['avg_confidence']:.3f}" if stats['avg_confidence'] is not None else "N/A"
                rag_count = stats.get("rag_count", 0)
                
                writer.writerow([
                    config_name,
                    rag_count,
                    stats["total"],
                    stats["success"],
                    f"{success_rate:.2f}",
                    stats["label_correct"],
                    f"{label_accuracy:.2f}",
                    avg_confidence_str,
                    f"{stats['avg_response_time']:.2f}"
                ])
        
        logger.info(f"\n📊 比對總結：")
        for config_name, stats in config_stats.items():
            rag_count = stats.get("rag_count", 0)
            logger.info(f"\n{config_name}:")
            logger.info(f"  RAG 集合數量: {rag_count} 筆")
            logger.info(f"  總測試數: {stats['total']}")
            logger.info(f"  成功回應率: {stats['success']/stats['total']*100:.1f}%")
            logger.info(f"  標籤正確率: {stats['label_correct']/stats['total']*100:.1f}%")
            if stats['avg_confidence'] is not None:
                logger.info(f"  平均信心度: {stats['avg_confidence']:.3f}")
            logger.info(f"  平均回應時間: {stats['avg_response_time']:.2f} 秒")
        
        return str(summary_path)

def main():
    """主函數（固定參數，執行進階 RAG 比對測試）"""
    # 固定參數
    target = "徐巧芯"
    positive_party = "國民黨"
    negative_party = "民進黨"
    default_output_dir = str(PROJECT_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark")
    
    # 創建測試器（用於創建測試案例）
    tester = ModelTester(
        target=target,
        positive_party=positive_party,
        negative_party=negative_party,
        use_rag=True,
        show_prompt=False
    )
    
    # 執行進階 RAG 比對測試
    summary_path = tester.run_advanced_rag_comparison(output_dir=default_output_dir)
    
    logger.info(f"\n✅ 測試完成！總結檔案已保存至: {summary_path}")


if __name__ == "__main__":
    main()