#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
台灣政治立場分析實驗室（Agentic 模式）
- LangGraph 五代理人：A 黑話提取 → B RAG 事實 → C Judge → E Critic 閉環。
- 聯網搜尋：Search Agent 固定使用 Gemini（與 Judge 模型無關）。
   若用 --model ollama，Judge 用 Ollama；Search 仍用 Gemini 聯網。
- 搜尋新增記錄：當 RAG 查無時觸發搜尋並新增，會寫入 outputs/ai_benchmark/search_additions/search_additions.csv。
- 使用前若需 Golden RAG：執行時會自動檢查並在缺漏時建立（依 seed_golden_rag_knowledge）。
"""

import csv
import json
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from typing import TypedDict
except ImportError:
    TypedDict = dict

try:
    from langgraph.graph import StateGraph, END
    _HAS_LANGGRAPH = True
except ImportError:
    StateGraph = END = None
    _HAS_LANGGRAPH = False

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent.parent
REPO_ROOT = BACKEND_DIR.parent
for _p in (SCRIPT_DIR, REPO_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)

RAG_PATH = BACKEND_DIR / "rag_memory"
OUTPUT_DIR = REPO_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark"
OUTPUT_EXPERIMENTS = OUTPUT_DIR / "experiments"
OUTPUT_SEARCH_ADDITIONS = OUTPUT_DIR / "search_additions"
GOLDEN_COLLECTION_NAME = "political_stance_golden_knowledge_bge_m3"
DEFAULT_RAG_COLLECTION_NAME = "political_stance_training_bge_m3"
TARGET = "徐巧芯"
POSITIVE_PARTY = "國民黨"
NEGATIVE_PARTY = "民進黨"
CONFIDENCE_THRESHOLD = 0.7
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
QWEN_MODEL = os.getenv("QWEN_MODEL", "qwen2.5:14b")

if _HAS_LANGGRAPH and TypedDict is not dict:

    class AgentState(TypedDict, total=False):
        message: str
        post_context: str
        entities: List[str]
        facts: str
        local_rag_empty: bool
        detect_vibe: str
        sentiment: str
        reasoning: str
        confidence: float
        retry_count: int
        has_error: bool
        critic_feedback: str
        critic_fixed_label: str
        thought_parts: List[str]
        rag_usage: str
        search_results: List[Dict[str, str]]
else:
    AgentState = dict





def _benchmark_date_prefix(model_label: str = "Ollama") -> str:
    """回傳 [日期]_[模型] 前綴，例：20260207_Qwen14B。"""
    date_str = datetime.now().strftime("%Y%m%d")
    if "ollama" in (model_label or "").lower() or "qwen" in (model_label or "").lower():
        model_suffix = "Qwen14B"
    elif "gemini" in (model_label or "").lower():
        model_suffix = "Gemini"
    else:
        model_suffix = (model_label or "Model").replace(" ", "")
    return f"{date_str}_{model_suffix}"


def _build_stance_graph(
    target: str,
    positive_party: str,
    negative_party: str,
    call_llm_fn: Any,
    get_facts_fn: Any,
    max_critic_retries: int = 1,
    add_to_golden_rag_fn: Any = None,
    call_llm_search_fn: Any = None,
    search_add_log_path: Optional[Path] = None,
):
    """建構 LangGraph：extractor → retriever → [Router] → search_agent → rag_agent(查無事實時) | judge → critic。
    Search Agent：Google 搜尋（固定使用 Gemini 聯網，與 Judge 模型無關）。
    RAG Agent：將搜尋結果整理成 seed 格式並寫入 ChromaDB，再交給 Judge。
    若有 search_add_log_path，會將「原始詞彙、搜尋結果、新增條目」寫入該 CSV。"""
    if not _HAS_LANGGRAPH or StateGraph is None:
        return None
    has_search = callable(call_llm_search_fn)
    add_rag_fn = add_to_golden_rag_fn if callable(add_to_golden_rag_fn) else (lambda x: None)

    def _call_llm(prompt: str, **kwargs) -> dict:
        out = call_llm_fn(prompt, **kwargs)
        res = out[0] if isinstance(out, (tuple, list)) and len(out) > 0 else out
        return res if isinstance(res, dict) else {}

    def node_extractor(state: dict) -> dict:
        ctx_block = ""
        if state.get("post_context") and state.get("post_context", "").strip():
            ctx_block = f'\n【參考貼文/上下文】\n{state.get("post_context", "").strip()[:1500]}\n\n'
        prompt = f"""
任務：結構拆解員。提取主角與主受詞權重。
1. 主角：留言在針對誰？保留原詞（如：900、吳需要、靈逃、小草、領銜人、罷免團體）。
2. **主受詞**：若同時提到多方（如「民進黨...國民黨...」），誰是「最主要的被攻擊/被批評對象」？以句尾或結論為準。
3. 主受詞陣營：我方(國民黨/徐巧芯/凌濤/小草/民眾黨) 或 敵方(民進黨/罷免團體/青鳥)。
4. 語氣：同情/反諷/無。
{ctx_block}留言: "{state['message']}"

只輸出 JSON: {{"entities": ["詞1","詞2"], "primary_target": "主受詞", "primary_camp": "我方或敵方", "tone": "同情/反諷/無"}}
"""
        res = _call_llm(prompt)
        raw = res.get("entities") or res.get("targets") or res.get("entity_list") or []
        if not raw and res.get("target"):
            raw = [res.get("target")]
        entities = []
        if isinstance(raw, list):
            for e in raw:
                if isinstance(e, dict):
                    entities.append(e.get("target_name") or e.get("name") or str(e))
                elif isinstance(e, str):
                    entities.append(e.strip())
        elif isinstance(raw, str):
            entities = [e.strip() for e in re.split(r"[,，、]", raw) if e.strip()]
        entities = [x for x in entities if x]
        tone = (res.get("tone") or "").strip() or ""
        primary_camp = (res.get("primary_camp") or "").strip() or ""
        parts = (state.get("thought_parts") or []) + ["[A]Spotter"]
        return {"entities": entities, "thought_parts": parts, "detect_vibe": tone, "primary_camp": primary_camp}

    def node_retriever(state: dict) -> dict:
        entity_items, context_items = get_facts_fn(state["message"], state.get("entities") or [])
        all_items = (entity_items or []) + (context_items or [])
        has_any = bool(all_items)
        facts = "【已知事實清單】\n"
        for d in all_items:
            s = (d if isinstance(d, str) else str(d)).strip()
            if s:
                facts += f"- {s}\n"
        if not has_any:
            facts = "查無資料，請依一般常識判斷陣營。"
        if len(facts) > 600:
            facts = facts[:600] + "\n...[略]"
        usage_list = []
        for item in all_items:
            m = re.search(r"【字典】(.+?) ->", str(item))
            if m:
                usage_list.append(m.group(1).strip())
        usage_str = ",".join(sorted(set(usage_list))) if usage_list else ""
        parts = (state.get("thought_parts") or []) + ["[B]RAG"]
        return {"facts": facts, "local_rag_empty": not has_any, "thought_parts": parts, "rag_usage": usage_str}

    def node_judge(state: dict) -> dict:
        feedback = state.get("critic_feedback") or ""
        tone = state.get("detect_vibe") or ""
        primary_camp = state.get("primary_camp") or ""
        feedback_block = f"\n【質檢指正】：{feedback}\n請重讀 RAG 事實並依敵損=我利重判。\n" if feedback else ""
        camp_hint = f"\n【A 主受詞陣營】{primary_camp}。若為我方且留言在罵，優先判 NEGATIVE。\n" if primary_camp else ""
        base = f"""
你現在是【國民黨中央黨部】資深輿情顧問。分析留言對【{target} (我方)】的損益。
{feedback_block}{camp_hint}

【事實背景】：{state['facts']}

【損益憲法 - 我方受傷優先】
1. **NEGATIVE 優先**：罵國民黨、罵徐巧芯、罵凌濤、罵小草、罵民眾黨、支持罷免、讚美領銜人 → 一律 NEGATIVE。
2. **若兩邊都罵**（如「民進黨出國做事，國民黨縣長玩樂」）：主受詞為我方 → NEGATIVE。我方名譽受損大於敵方受傷。
3. **POSITIVE**：僅在「純粹罵敵方」或「支持我方」時判 POSITIVE。罵敵人再髒也是 POSITIVE。
4. 禁止 NEUTRAL。

留言內容："{state['message']}"
"""
        if state.get("post_context") and state.get("post_context", "").strip():
            base += f'\n【參考貼文】{state.get("post_context", "").strip()[:500]}...\n'
        base += """
只輸出 JSON，禁止其他文字：
{{"identified_subject": "留言針對的主角", "subject_camp": "我方/敵方/無", "impact": "加分/減分", "sentiment": "POSITIVE/NEGATIVE"}}
"""
        prompt = base
        res = _call_llm(prompt, num_predict=512)
        sentiment = (res.get("sentiment") or res.get("Sentiment") or res.get("Label") or "NEGATIVE")
        if isinstance(sentiment, str):
            sentiment = sentiment.strip().upper()
        if "POS" in sentiment:
            sentiment = "POSITIVE"
        elif sentiment not in ("POSITIVE", "NEGATIVE"):
            sentiment = "NEGATIVE"
        reasoning = res.get("impact") or res.get("strategic_impact") or res.get("reasoning") or ""
        parts = (state.get("thought_parts") or []) + [f"[C]{sentiment}"]
        return {"sentiment": sentiment, "reasoning": reasoning, "thought_parts": parts}

    def node_critic(state: dict) -> dict:
        if (state.get("retry_count") or 0) >= max_critic_retries:
            return {"has_error": False}
        facts_str = (state.get("facts") or "")[:400]
        msg = state.get("message", "")
        sent = state.get("sentiment", "")
        prompt = f"""
你是立場稽核員。軍師 C 初步判定為 "{sent}"。
【唯一任務】：檢查 C 是否「誤傷友軍」或「放過敵人」。

【強制糾錯紅線】
1. 留言在罵「民進黨/綠營/青鳥/罷免團體/領銜人」，C 卻判 NEGATIVE → has_error: true（罵敵人應為 POSITIVE）。
2. 留言在支持「罷免、連署」，C 卻判 POSITIVE → has_error: true。
3. 留言在罵「國民黨/徐巧芯/凌濤/小草/民眾黨」，C 卻判 POSITIVE → has_error: true（罵友軍應為 NEGATIVE）。

【不干預條款 - 禁止改判 POSITIVE】
若留言在罵我方（國民黨/徐巧芯/凌濤/小草），不論是否有罵民進黨，C 判 NEGATIVE 就是正確的。has_error 必須為 false，禁止改判為 POSITIVE。（兩邊都罵時，我方受傷優先。）

其餘情況一律 has_error: false。

事實：{facts_str}
留言："{msg}"

只輸出 JSON: {{"has_error": bool, "feedback": "指正原因"}}
"""
        res = _call_llm(prompt, num_predict=256)
        has_err = res.get("has_error") is True or (isinstance(res.get("has_error"), str) and str(res.get("has_error")).lower() == "true")
        feedback = res.get("feedback") or ""
        parts = (state.get("thought_parts") or []) + [f"[E]Err={has_err}"]
        return {
            "has_error": has_err,
            "critic_feedback": feedback,
            "retry_count": (state.get("retry_count") or 0) + 1,
            "thought_parts": parts,
        }

    def _do_search(term: str) -> str:
        if not has_search:
            return ""
        try:
            search_prompt = f"請利用聯網功能搜尋：'{term}' 是誰？他在台灣政治屬於哪方陣營？簡短說明。"
            raw = call_llm_search_fn(search_prompt, use_search=True)
            raw_res = raw[0] if isinstance(raw, (tuple, list)) and len(raw) > 0 else raw
            txt = (raw_res.get("search_result", "") if isinstance(raw_res, dict) else str(raw_res) or "")
            if txt and len(txt) > 20 and "ERROR" not in str(raw_res.get("Label", "")):
                return txt[:400]
        except Exception as e:
            logger.debug("Gemini search failed: %s", e)
        return ""

    def node_search_agent(state: dict) -> dict:
        entities = state.get("entities") or []
        search_results = []
        for term in entities[:5]:
            term = (term or "").strip()
            if not term:
                continue
            raw_text = _do_search(term)
            if raw_text:
                search_results.append({"term": term, "raw_text": raw_text})
        parts = (state.get("thought_parts") or []) + ["[B]Search"]
        return {"search_results": search_results, "thought_parts": parts}

    def _append_search_add_log(term: str, raw_text: str, doc_line: str, message: str) -> None:
        if not search_add_log_path:
            return
        try:
            OUTPUT_SEARCH_ADDITIONS.mkdir(parents=True, exist_ok=True)
            write_header = not search_add_log_path.exists()
            with open(search_add_log_path, "a", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                if write_header:
                    w.writerow(["時間", "留言內容", "原始詞彙_RAG無", "搜尋結果", "新增條目"])
                msg_short = (message or "")[:100].replace("\n", " ").replace("\r", "")
                w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg_short, term, raw_text[:300], doc_line])
            logger.info("搜尋新增已記錄: %s -> %s (見 %s)", term, doc_line[:50], search_add_log_path)
        except Exception as e:
            logger.debug("search_add_log 寫入失敗: %s", e)

    def node_rag_agent(state: dict) -> dict:
        search_results = state.get("search_results") or []
        formatted_entries = []
        message = state.get("message") or ""
        for item in search_results:
            term = item.get("term") or ""
            raw_text = item.get("raw_text") or ""
            if not term or not raw_text:
                continue
            prompt = f"""根據以下搜尋結果，將「{term}」整理成 RAG 字典格式。
搜尋結果：{raw_text[:300]}

格式規則（與 seed_golden_rag_knowledge 一致）：
- 若為人名/組織：subject 為標準名，camp 為 國民黨/民進黨/民眾黨，description 用【身分】開頭說明職稱。
- 若為綽號/黑話：subject 為對象名，description 用【貶稱】或【褒稱】或【暱稱】說明含義。

只輸出 JSON，禁止其他文字：
{{"subject": "標準名或對象", "camp": "國民黨或民進黨或民眾黨或空字串", "description": "【身分】或【貶稱】或【褒稱】開頭的說明"}}
"""
            res = _call_llm(prompt, num_predict=256)
            subject = (res.get("subject") or "").strip() or term
            camp = (res.get("camp") or "").strip()
            desc = (res.get("description") or "").strip()
            if not desc:
                desc = f"【搜尋】{raw_text[:80]}"
            doc_line = f"【字典】{term} -> {subject} ({camp}) [{desc}]"
            formatted_entries.append(doc_line)
            add_rag_fn([doc_line])
            _append_search_add_log(term, raw_text, doc_line, message)
        combined = state.get("facts") or ""
        if formatted_entries:
            combined = "【已知事實清單】\n" + "\n".join(f"- " + e for e in formatted_entries)
            if len(combined) > 600:
                combined = combined[:600] + "\n...[略]"
        else:
            combined = (state.get("facts") or "") + "\n【搜尋無結果】請依一般常識判斷。"
        parts = (state.get("thought_parts") or []) + ["[B]RAG"]
        return {"facts": combined, "thought_parts": parts}

    workflow = StateGraph(AgentState if _HAS_LANGGRAPH and AgentState is not dict else dict)
    workflow.add_node("extractor", node_extractor)
    workflow.add_node("retriever", node_retriever)
    workflow.add_node("judge", node_judge)
    workflow.add_node("critic", node_critic)
    if has_search:
        workflow.add_node("search_agent", node_search_agent)
        workflow.add_node("rag_agent", node_rag_agent)
        def _route_after_b(state: dict):
            facts_str = (state.get("facts") or "") or ""
            empty = state.get("local_rag_empty") or "查無" in facts_str or "查無資料" in facts_str or "無背景" in facts_str
            if empty and (state.get("entities")):
                return "search_agent"
            return "judge"
        workflow.add_conditional_edges("retriever", _route_after_b, {"search_agent": "search_agent", "judge": "judge"})
        workflow.add_edge("search_agent", "rag_agent")
        workflow.add_edge("rag_agent", "judge")
    else:
        workflow.add_edge("retriever", "judge")
    workflow.set_entry_point("extractor")
    workflow.add_edge("extractor", "retriever")
    workflow.add_edge("judge", "critic")
    workflow.add_conditional_edges("critic", lambda x: "judge" if x.get("has_error") else END, {"judge": "judge", END: END})
    return workflow.compile()


def _ensure_golden_rag():
    """若 Golden RAG 不存在或為空，則建立。"""
    try:
        from seed_golden_rag_knowledge import run_seed_golden_rag
    except ModuleNotFoundError:
        try:
            from backend.analytics.scripts.seed_golden_rag_knowledge import run_seed_golden_rag
        except ModuleNotFoundError:
            logger.warning("無法匯入 seed_golden_rag_knowledge，跳過自動建立 Golden RAG")
            return
    golden_path = RAG_PATH / GOLDEN_COLLECTION_NAME
    if golden_path.exists():
        try:
            import chromadb
            client = chromadb.PersistentClient(path=str(golden_path))
            coll = client.get_collection(name=GOLDEN_COLLECTION_NAME)
            n = coll.count()
            if n > 0:
                logger.info("Golden RAG 已存在且非空，跳過建立")
                return
        except Exception:
            pass
    logger.info("建立或補齊 Golden RAG...")
    run_seed_golden_rag(tester=None, clear=False, collection_name=GOLDEN_COLLECTION_NAME)
    logger.info("Golden RAG 就緒")


def _find_latest_test_csv(project_root: Path) -> Path:
    """在 backend/analytics/outputs/test_data 下找最新測試 CSV。"""
    search_dir = project_root / "backend" / "analytics" / "outputs" / "test_data"
    if not search_dir.exists():
        return None
    candidates = [f for f in search_dir.rglob("*.csv") if f.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _robust_json_parse(text: str) -> dict:
    """從 LLM 輸出穩健提取 JSON；含括號配對邏輯，防截斷與 LaTeX 干擾。"""
    def _brace_block(s: str, from_idx: int) -> str:
        if from_idx < 0 or from_idx >= len(s):
            return ""
        depth = 0
        for i in range(from_idx, len(s)):
            if s[i] == "{":
                depth += 1
            elif s[i] == "}":
                depth -= 1
                if depth == 0:
                    return s[from_idx : i + 1]
        return ""

    if not text or not isinstance(text, str):
        return {"Label": "ERROR"}
    clean = re.sub(r"```json\s*", "", text, flags=re.IGNORECASE)
    clean = re.sub(r"```", "", clean).strip()
    start = clean.find("{")
    if start == -1:
        sent_match = re.search(r'"(?:sentiment|Sentiment|Label)"\s*:\s*"(POSITIVE|NEGATIVE|NEUTRAL)"', clean, re.I)
        if sent_match:
            return {"Sentiment": sent_match.group(1), "Label": sent_match.group(1), "Confidence": 0.5}
        return {"Label": "ERROR", "Thought": "No JSON", "Confidence": 0.0}
    candidate = _brace_block(clean, start)
    if candidate:
        try:
            return json.loads(candidate)
        except Exception:
            pass
    json_blocks_greedy = re.findall(r'\{.*\}', clean, re.DOTALL)
    if json_blocks_greedy:
        try:
            return json.loads(json_blocks_greedy[-1])
        except Exception:
            pass
    try:
        decoder = json.JSONDecoder()
        obj, _ = decoder.raw_decode(clean[start:])
        return obj
    except Exception:
        for idx in range(len(clean) - 1, start - 1, -1):
            if clean[idx] == "{":
                block = _brace_block(clean, idx)
                if block and ("sentiment" in block.lower() or "Sentiment" in block):
                    try:
                        return json.loads(block)
                    except Exception:
                        continue
        match = re.search(r"(\{.*\})", clean, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except Exception:
                pass
        sent_match = re.search(r'"(?:sentiment|Sentiment|Label)"\s*:\s*"(POSITIVE|NEGATIVE|NEUTRAL)"', clean, re.I)
        if sent_match:
            return {"Sentiment": sent_match.group(1), "Label": sent_match.group(1), "Confidence": 0.5}
    return {"Label": "ERROR", "Thought": str(text)[:200], "Confidence": 0.0}


def _normalize_llm_output(obj: dict) -> dict:
    """強制標準化 Key，容錯短版 C 輸出（identified_target, target_camp, user_action, math）。"""
    if not isinstance(obj, dict):
        return obj
    normalized = dict(obj)
    for k, v in list(obj.items()):
        low = k.lower()
        if "sentiment" in low or "label" in low:
            normalized["Sentiment"] = normalized.get("Sentiment", v)
            normalized["Label"] = normalized.get("Label", v)
        if "conf" in low:
            normalized["Confidence"] = normalized.get("Confidence", v)
        if "reason" in low or "thought" in low or low == "math":
            normalized["Reasoning"] = normalized.get("Reasoning", v)
            normalized["Thought"] = normalized.get("Thought", v)
        if "identified_target" in low or (low == "target" and "identified" not in str(obj)):
            normalized["target"] = normalized.get("target", v)
        if "target_camp" in low:
            normalized["camp_val"] = normalized.get("camp_val", v)
        if "user_action" in low:
            normalized["action_val"] = normalized.get("action_val", v)
    return normalized


def _extract_json(text: str) -> dict:
    """穩健解析 JSON 並標準化 key（Sentiment/Label, Confidence, Reasoning/Thought）。"""
    obj = _robust_json_parse(text)
    return _normalize_llm_output(obj)


class ModelTester:
    def __init__(
        self,
        target: str = TARGET,
        positive_party: str = POSITIVE_PARTY,
        negative_party: str = NEGATIVE_PARTY,
        golden_rag_collection_name: str = None,
    ):
        self.target = target or TARGET
        self.positive_party = positive_party or POSITIVE_PARTY
        self.negative_party = negative_party or NEGATIVE_PARTY
        self.use_rag = False
        self.use_golden_rag = True
        self.golden_rag_collection_name = golden_rag_collection_name or GOLDEN_COLLECTION_NAME
        self.rag_collection_name = DEFAULT_RAG_COLLECTION_NAME
        self.use_agentic_pipeline = True
        self.golden_rag_collection = None
        self.rag_collection = None
        self._init_rag_system()

    def _init_rag_system(self):
        import chromadb
        from sentence_transformers import SentenceTransformer
        import torch
        
        device = "cuda" if torch.cuda.is_available() else "cpu"
        emb_model = SentenceTransformer("BAAI/bge-m3", device=device)

        class _Emb:
            def __init__(self, m):
                self.model = m
                self._name = "BAAI/bge-m3"
            
            def name(self):
                return self._name
                
            # 🔥 ChromaDB 0.4.16+ 強制要求參數名稱必須是 'input'
            def __call__(self, input): 
                # 處理單一字串的情況
                if isinstance(input, str):
                    input = [input]
                
                # 🔥 修正處：這裡原本寫成 x，必須改成 input
                e = self.model.encode(input, normalize_embeddings=True, show_progress_bar=False)
                
                # 轉回 List
                return e.tolist() if hasattr(e, "tolist") else e

            # 兼容舊版或其他調用方式
            def embed_query(self, x):
                return self.__call__(x)

        emb_fn = _Emb(emb_model)
        if self.use_golden_rag:
            p = RAG_PATH / self.golden_rag_collection_name
            p.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=str(p))
            self.golden_rag_collection = client.get_or_create_collection(
                name=self.golden_rag_collection_name, embedding_function=emb_fn
            )
        if self.use_rag:
            p = RAG_PATH / self.rag_collection_name
            p.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=str(p))
            try:
                self.rag_collection = client.get_or_create_collection(
                    name=self.rag_collection_name, embedding_function=emb_fn
                )
            except Exception:
                self.rag_collection = None

    def _get_golden_keywords_for_contains(self) -> list:
        """SimpleKeywordRetriever：從 Golden RAG 載入 (keyword, document) 清單，供 message 內 string.contains 掃描。僅依賴 Golden 集合，懶加載並快取。"""
        if getattr(self, "_golden_keyword_docs", None) is not None:
            return self._golden_keyword_docs
        self._golden_keyword_docs = []
        coll = self.golden_rag_collection
        if not coll:
            return self._golden_keyword_docs
        try:
            data = coll.get(limit=1000, include=["metadatas", "documents"])
            metas = data.get("metadatas") or []
            docs = data.get("documents") or []
            if not metas and not docs:
                try:
                    data = coll.get(where={"category": "dictionary"}, limit=1000, include=["metadatas", "documents"])
                    metas = data.get("metadatas") or []
                    docs = data.get("documents") or []
                except Exception:
                    pass
            for i, meta in enumerate(metas):
                kw = meta.get("keyword") if isinstance(meta, dict) else None
                doc = docs[i] if i < len(docs) else None
                if kw and doc and isinstance(kw, str):
                    self._golden_keyword_docs.append((kw.strip(), doc if isinstance(doc, str) else str(doc)))
        except Exception as e:
            logger.debug("Golden keywords contains cache failed: %s", e)
        return self._golden_keyword_docs

    def _get_rag_hybrid(self, message: str, entities: list, n_results: int = 15) -> tuple:
        """混合檢索：SimpleKeywordRetriever(contains) ＋ 關鍵字精確匹配 ＋ 向量查詢，回傳 (entity_items, context_items)。"""
        entity_items = []
        entities = entities or []
        combined_text = (message or "") + " " + " ".join(str(e).strip() for e in entities if e)
        keyword_docs = self._get_golden_keywords_for_contains()
        for kw, doc in keyword_docs:
            if kw in combined_text and doc and doc not in entity_items:
                entity_items.append(doc)
        for coll in (self.golden_rag_collection, self.rag_collection):
            if not coll or not entities:
                continue
            try:
                for term in entities[:15]:
                    if not term or not isinstance(term, str):
                        continue
                    term = term.strip()
                    if not term:
                        continue
                    try:
                        r = coll.get(where={"keyword": {"$eq": term}}, limit=3)
                    except Exception:
                        try:
                            r = coll.get(where={"keyword": term}, limit=3)
                        except Exception:
                            continue
                    docs = r.get("documents") or []
                    for doc in docs:
                        if doc and doc not in entity_items:
                            entity_items.append(doc if isinstance(doc, str) else str(doc))
            except Exception as e:
                logger.debug("RAG keyword match error: %s", e)
        search_queries = [e.strip() for e in entities[:10] if e and isinstance(e, str) and str(e).strip()]
        search_queries.append(message)
        queries = search_queries if search_queries else [message]
        per_query = max(5, n_results // max(1, len(queries)))
        vector_all = []
        for coll, use_it in [
            (self.golden_rag_collection, self.use_golden_rag),
            (self.rag_collection, self.use_rag),
        ]:
            if not coll or not use_it:
                continue
            try:
                total = coll.count() or 1
                r = coll.query(
                    query_texts=queries,
                    n_results=min(per_query, max(1, total)),
                )
                docs = r.get("documents") or []
                seen = set(entity_items)
                for sublist in docs:
                    for doc in sublist or []:
                        if doc and doc not in seen:
                            vector_all.append(doc if isinstance(doc, str) else str(doc))
                            seen.add(doc)
            except Exception as e:
                logger.debug("RAG query error: %s", e)
        seen_entity = set(entity_items)
        context_items = [x for x in vector_all if x not in seen_entity][:6]
        return (entity_items, context_items)

    def _format_facts_for_judge(self, rag_items: list) -> str:
        """將 RAG 檢索結果格式化成對照清單：[實體名] (陣營/屬性): 描述，供 Judge 顯性對表。"""
        if not rag_items:
            return "查無此人或團體的資料，請依常識判斷陣營。"
        lines = []
        for item in rag_items:
            s = (item if isinstance(item, str) else str(item)).strip()
            if s:
                if "(" in s and ")" in s and ("我方" in s or "敵方" in s or "陣營" in s):
                    lines.append(f"- {s}")
                else:
                    lines.append(f"- [條目] {s}")
        return "【已知事實】\n" + "\n".join(lines)

    def add_to_golden_rag(self, entries: list) -> int:
        """自我進化 RAG：將黃金格式條目寫入 Golden ChromaDB。與 seed_golden_rag_knowledge 格式一致。
        entries 為【字典】keyword -> subject (camp) [description] 字串列表。"""
        if not self.golden_rag_collection or not entries:
            return 0
        import uuid
        docs, metas, ids = [], [], []
        for raw in entries:
            line = (raw if isinstance(raw, str) else str(raw)).strip()
            if not line or "【字典】" not in line:
                continue
            m = re.search(r"【字典】\s*(.+?)\s*->\s*(.+)", line)
            keyword = m.group(1).strip() if m else line.replace("【字典】", "").split("->")[0].strip()
            rest = m.group(2).strip() if m else (line.split("->", 1)[-1].strip() if "->" in line else "")
            camp = ""
            description = ""
            subject = rest
            camp_m = re.search(r"\(([^)]*)\)", rest)
            desc_m = re.search(r"\[([^\]]*)\]", rest)
            if camp_m:
                camp = camp_m.group(1).strip()
            if desc_m:
                description = desc_m.group(1).strip()
                subject = re.sub(r"\s*\([^)]*\)\s*\[[^\]]*\]\s*$", "", rest).strip() or rest.split("(")[0].strip()
            else:
                subject = re.sub(r"\s*\([^)]*\)\s*$", "", rest).strip() or rest
            value = f"{subject} ({camp})" if camp else subject
            entry_type = "IDENTITY" if "【身分】" in description else "SLANG"
            metas.append({
                "keyword": keyword,
                "value": value,
                "description": description,
                "camp": camp,
                "type": entry_type,
                "standard_name": subject,
                "category": "dictionary",
                "source": "self_evolve",
            })
            docs.append(line)
            ids.append(str(uuid.uuid4()))
        if not docs:
            return 0
        try:
            self.golden_rag_collection.add(documents=docs, metadatas=metas, ids=ids)
            if hasattr(self, "_golden_keyword_docs"):
                self._golden_keyword_docs = None
            logger.info("Self-Evolving RAG: 寫入 %d 條", len(docs))
            return len(docs)
        except Exception as e:
            logger.warning("add_to_golden_rag 失敗: %s", e)
            return 0

    def _build_prompt_agent_a(self, message: str) -> str:
        """Agent A: 精準掃描器；原樣提取＋語境偵測（同情/反諷/直接）。"""
        return f"""
你是一個精準的文本切分器。找出留言中「被評論、被罵或被讚」的對象，輸出原文代號不縮減。
規則：1) 提取【原始名稱】完整字串（如「吳需要」不可只寫「吳」）。2) 判斷動作：支持/攻擊。3) 判斷語境 detect_vibe：若為慰勞、加油、辛苦了→同情；若為反諷、好同志、德政→反諷；否則→直接。

留言："{message}"

請只輸出 JSON：{{"targets": ["原始詞1", "原始詞2"], "target": "主要對象（可與 targets[0] 同）", "action": "支持或攻擊", "detect_vibe": "同情或反諷或直接"}}
"""

    def _build_prompt_agent_c(self, message: str, facts: str) -> str:
        """Agent C: 損益憲法（選擇題，不要算術）；禁止因髒話改判負向。"""
        return f"""
任務：你是【{self.target}（我方/{self.positive_party}）】的資深輿情分析官。請判斷留言立場（選擇題，不要算術）。

【事實背景】
{facts}

【判定標籤憲法 - 嚴格執行】
1. 誰是目標？：這句話是在貶損誰？或是支持誰？
2. 損益分析：
   - 若留言是【攻擊敵方(民進黨/青鳥)】：這對我方有利，必須判 POSITIVE。
   - 若留言是【支持我方(國民黨/藍營)】：這對我方有利，必須判 POSITIVE。
   - 若留言是【同情我方受害者(說辛苦了)】：這對我方有利，必須判 POSITIVE。
   - 反之，若攻擊我方或支持敵方，判定為 NEGATIVE。

【核心禁令】
禁止因留言包含髒話、羞辱詞而直接判定為 NEGATIVE。我們要的是「政治立場」而非「禮貌程度」。

留言："{message}"

只輸出 JSON（不要數學公式）：
{{"target": "受詞名稱", "target_camp": "我方/敵方", "action": "攻擊/支持/同情", "impact": "利多/利空", "sentiment": "POSITIVE/NEGATIVE/NEUTRAL", "reasoning": "分析受詞與我方的損益關係"}}
"""

    def _build_prompt_agent_d(self, message: str, reasoning: str, sentiment: str) -> str:
        """Agent D: 信心度與不確定性評估。"""
        return f"""
請評估以下判斷的「信心度」(0-100)。考慮：留言是否模糊、是否含「好像/可能/聽說」、推理是否與留言一致。

留言：{message}
初步判斷：{sentiment}
推論：{reasoning}

若信心低於 70 請註明「需人工審核」或「資訊不足」。
只輸出 JSON：{{"confidence_score": 0-100, "flag": "正常/需人工審核/資訊不足", "reason": "簡短說明"}}
"""

    def _build_prompt_agent_e(self, message: str, facts: str, sentiment: str, reasoning: str) -> str:
        """Agent E: 反向立場檢察官；依政治利害檢查，不強化情緒直覺。"""
        return f"""
任務：你是立場質檢員（反向立場檢察官）。依「政治利害」檢查 C 的判定，不要強化情緒直覺。

【檢查點】
1. 模型是否被「髒話」迷惑而忽略了「罵的是敵人」？ 罵敵人 = 對我方有利 = 應判 POSITIVE。
2. 模型是否忽略了「辛苦了」這類同情詞？ 同情我方 = 應判 POSITIVE。
3. 模型是否沒看出這是在諷刺？ 反諷敵方 = 應判 POSITIVE。

【事實】{facts[:600]}
【留言】{message}
【C 的判定】{sentiment} — {reasoning}

若發現 Agent C 判錯了（例如罵民進黨卻判 NEGATIVE），請 has_error: true，並在 feedback 中要求 C 依據「政治利害」重判。
只輸出 JSON: {{"has_error": true或false, "feedback": "指正理由（依政治立場損益）"}}
"""

    def _summarize_long_message(self, message: str, max_len: int = 1000) -> str:
        """長文本 (>max_len 字) 先摘要再送流程，降低 token 消耗與回應時間。"""
        if len(message) <= max_len:
            return message
        try:
            prompt = f"""將以下留言濃縮為 300 字以內重點，必須保留：攻擊/支持的對象（民進黨、國民黨、罷免團體等）、立場傾向。
留言：{message[:2500]}

只輸出 JSON：{{"summary": "重點摘要"}}"""
            res = self.call_ollama_model(prompt, num_predict=400)[0]
            summary = (res.get("summary") or res.get("摘要") or "").strip()
            if summary and len(summary) > 50:
                return f"[長文摘要] {summary[:600]}"
        except Exception:
            pass
        return message[:800] + "...[後略]"

    def run_agentic_pipeline(self, case: dict, use_gemini: bool) -> tuple:
        """五代理人流程：優先使用本檔 LangGraph 閉環，否則走線性 fallback。回傳 (pred, confidence, thought, total_sec)。"""
        message = (case.get("message") or case.get("留言內容") or case.get("原始留言") or "").strip()
        message = self._summarize_long_message(message)
        post_context = (case.get("post_context") or case.get("上下文") or case.get("原文") or case.get("父留言") or "").strip()
        if post_context and len(post_context) > 1000:
            post_context = post_context[:800] + "...[後略]"
        def _call_ollama(prompt: str, **kwargs):
            return self.call_ollama_model(prompt, **kwargs)

        call_fn = self.call_gemini_model if use_gemini else _call_ollama
        get_facts_fn = lambda msg, entities: self._get_rag_hybrid(msg, entities)
        add_rag_fn = (lambda entries: self.add_to_golden_rag(entries)) if (self.use_golden_rag and os.getenv("SELF_EVOLVE_RAG", "").strip().lower() in ("1", "true", "yes")) else (lambda entries: None)
        call_llm_search_fn = self.call_gemini_model
        search_log = OUTPUT_SEARCH_ADDITIONS / "search_additions.csv"
        graph = _build_stance_graph(
            self.target,
            self.positive_party,
            self.negative_party,
            call_fn,
            get_facts_fn,
            max_critic_retries=1,
            add_to_golden_rag_fn=add_rag_fn,
            call_llm_search_fn=call_llm_search_fn,
            search_add_log_path=search_log,
        )
        if graph is None:
            return ("", 0.0, "LangGraph unavailable", 0.0)
        t0 = time.perf_counter()
        initial = {
            "message": message,
            "post_context": post_context,
            "entities": [],
            "facts": "",
            "local_rag_empty": False,
            "detect_vibe": "",
            "sentiment": "",
            "reasoning": "",
            "confidence": 0.0,
            "retry_count": 0,
            "has_error": False,
            "critic_feedback": "",
            "thought_parts": [],
        }
        output = graph.invoke(initial)
        total_sec = time.perf_counter() - t0
        sentiment = (output.get("sentiment") or "").strip()
        if sentiment not in ("POSITIVE", "NEGATIVE", "NEUTRAL"):
            sentiment = ""
        confidence = float(output.get("confidence") or 0.5)
        parts = output.get("thought_parts") or []
        reasoning = (output.get("reasoning") or "")[:200]
        thought = " | ".join(parts) + " | " + reasoning
        rag_usage = output.get("rag_usage") or ""
        return (sentiment or "", confidence, thought, total_sec, rag_usage)

    def build_prompt(self, case: dict) -> str:
        message = (case.get("message") or case.get("留言內容") or case.get("原始留言") or "").strip()
        entity_items, context_items = self._get_rag_hybrid(message, [])
        rag_items = entity_items + context_items
        if rag_items:
            rag_context = "\n".join([f"- {item}" for item in rag_items])
        else:
            rag_context = "(無匹配字典，請依常識判斷)"
        return f"""
你是一個精通台灣政治攻防的分析師。你的任務是判斷用戶留言對於【目標對象: {self.target} ({self.positive_party})】的深層立場。

# Context (背景知識/RAG)
請優先參考以下事實來判斷人物陣營：
<facts>
{rag_context}
</facts>

# Logic (邏輯憲法)
請嚴格遵守以下 4 條規則進行判斷：
1. **敵我識別**：先找出留言中提到的「主角」是誰，並根據 <facts> 判斷他是【我方陣營({self.positive_party})】還是【敵對陣營({self.negative_party})】。
2. **正面立場 (POSITIVE)**：
   - 留言 **支持/稱讚/聲援** 【我方陣營 ({self.positive_party})】。
   - 留言 **攻擊/辱罵/嘲諷/要求下台** 【敵對陣營 ({self.negative_party})】 (敵人的敵人就是朋友)。
3. **負面立場 (NEGATIVE)**：
   - 留言 **攻擊/辱罵/嘲諷/罷免** 【我方陣營 ({self.positive_party})】。
   - 留言 **支持/稱讚/護航** 【敵對陣營 ({self.negative_party})】。
4. **特殊情況**
   - 若留言包含諷刺（反串），請以「實際意圖」為準。

# User Input
留言內容：{message}

# Output Format
請只輸出一個 JSON 物件，不要包含其他解釋文字，格式如下：
{{
  "Mentioned_Entity": "留言中主要提到的人名或團體 (例如: 賴皮獸, 葉元之)",
  "Entity_Camp": "該實體所屬陣營 (我方/敵方/中立，請依據 Facts 判斷)",
  "Action_Type": "攻擊" 或 "支持",
  "Sentiment_Label": "POSITIVE" 或 "NEGATIVE" 或 "NEUTRAL",
  "Reasoning": "簡短推論 (例如: 留言攻擊敵方陣營賴清德，故判定為支持{self.target})"
}}
"""

    def call_gemini_model(self, prompt: str, **kwargs):
        use_search = kwargs.pop("use_search", False)
        try:
            import google.generativeai as genai
            api_key = os.getenv("GEMINI_API_KEY")
            genai.configure(api_key=api_key)
            tools = [{"google_search_retrieval": {}}] if use_search else None
            model = genai.GenerativeModel(model_name="gemini-1.5-flash", tools=tools)
            t0 = time.perf_counter()
            response = model.generate_content(prompt)
            elapsed = time.perf_counter() - t0
            text = (response.text or "").strip()
            obj = _extract_json(text) if not use_search else {"search_result": text}
            return obj, elapsed, True, None
        except Exception as e:
            return {"Label": "ERROR", "Thought": str(e)}, 0.0, False, str(e)
    def call_ollama_model(self, prompt: str, num_predict: int = 2048, **kwargs):
        try:
            import requests
        except ImportError:
            return {"Label": "ERROR", "Thought": "requests not installed", "Confidence": 0.0}, 0.0, False, "requests not installed"
        payload = {"model": QWEN_MODEL, "prompt": prompt, "stream": False, "options": {"num_predict": num_predict, "temperature": 0}}
        try:
            t0 = time.perf_counter()
            r = requests.post(f"{OLLAMA_URL}/api/generate", json=payload, timeout=300)
            r.raise_for_status()
            text = (r.json().get("response") or "").strip()
            elapsed = time.perf_counter() - t0
            obj = _extract_json(text)
            return obj, elapsed, True, None
        except Exception as e:
            return {"Label": "ERROR", "Thought": str(e), "Confidence": 0.0}, 0.0, False, str(e)

    def load_test_cases_from_csv(self, csv_path: str) -> list:
        path = Path(csv_path)
        if not path.exists():
            return []
        cases = []
        with open(path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                message = (row.get("留言內容") or row.get("原始留言") or row.get("message") or "").strip()
                label = (row.get("人工修正後情感標籤") or row.get("預期標籤") or row.get("正確標籤") or row.get("expected_label") or "").strip()
                post_context = (row.get("上下文") or row.get("原文") or row.get("父留言") or row.get("貼文內容") or "").strip()
                if message:
                    cases.append({
                        "message": message,
                        "expected_label": label,
                        "用戶名稱": row.get("用戶名稱") or row.get("用戶名", ""),
                        "留言內容": message,
                        "預期標籤": label,
                        "post_context": post_context,
                        "上下文": post_context,
                    })
        return cases

    def run_benchmark(self, csv_path: str, use_gemini: bool = True, output_csv: bool = True, output_config_name: str = None, model_label: str = None, max_workers: int = 4) -> str:
        cases = self.load_test_cases_from_csv(csv_path)
        if not cases:
            logger.warning("無測試案例：%s", csv_path)
            return ""
        suffix = output_config_name or "agentic"
        model_label = model_label or ("Gemini" if use_gemini else "Qwen14B")
        prefix = _benchmark_date_prefix(model_label)
        OUTPUT_EXPERIMENTS.mkdir(parents=True, exist_ok=True)
        out_name = f"{prefix}_{suffix}.csv"
        out_path = OUTPUT_EXPERIMENTS / out_name
        n_cases = len(cases)
        workers = max(1, min(max_workers, n_cases))

        def _run_agentic(i: int, case: dict) -> tuple:
            pred, confidence, thought, duration, rag_usage = self.run_agentic_pipeline(case, use_gemini)
            exp = (case.get("expected_label") or "").strip().upper()
            if pred not in ("POSITIVE", "NEGATIVE", "NEUTRAL"):
                pred = ""
            is_correct = "是" if (pred == exp and exp) else "否"
            return (i, {
                "用戶名稱": case.get("用戶名稱", ""),
                "留言內容": case.get("message", ""),
                "預期標籤": exp,
                "預測標籤": pred,
                "Confidence": confidence,
                "Thought": thought,
                "是否正確": is_correct,
                "回應時間(秒)": f"{duration:.2f}",
                "上下文": case.get("post_context") or case.get("上下文") or "",
                "RAG使用": rag_usage,
            })

        rows = [None] * n_cases
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(_run_agentic, i, case): i for i, case in enumerate(cases)}
            done = 0
            for future in as_completed(futures):
                idx, row = future.result()
                rows[idx] = row
                done += 1
                if done % 20 == 0 or done == n_cases:
                    logger.info("已處理 %d / %d (workers=%d)", done, n_cases, workers)
        rows = [r for r in rows if r is not None]
        if output_csv and rows:
            with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)
            logger.info("結果已寫入：%s", out_path)
        return str(out_path) if (output_csv and rows) else ""


def main():
    import argparse
    parser = argparse.ArgumentParser(description="台灣政治立場分析實驗室（Agentic 模式）")
    parser.add_argument("--msg", type=str, help="單則留言快速測試")
    parser.add_argument("--model", default="ollama", choices=["gemini", "ollama"], help="Judge 推論模型（Search 固定用 Gemini）")
    parser.add_argument("--csv_file", default=None, help="測試 CSV 路徑（預設為 outputs/test_data 下最新）")
    parser.add_argument("--workers", type=int, default=6, help="並行數")
    parser.add_argument("--target", default=TARGET)
    parser.add_argument("--positive_party", default=POSITIVE_PARTY)
    parser.add_argument("--negative_party", default=NEGATIVE_PARTY)
    args = parser.parse_args()

    if getattr(args, "msg", None):
        _ensure_golden_rag()
        tester = ModelTester()
        pred, confidence, thought, duration, _ = tester.run_agentic_pipeline({"message": args.msg}, use_gemini=(args.model != "ollama"))
        print(json.dumps({"sentiment": pred, "confidence": confidence, "thought": thought, "duration_sec": round(duration, 2)}, ensure_ascii=False, indent=2))
        return 0

    csv_file = args.csv_file or _find_latest_test_csv(REPO_ROOT)
    if not csv_file:
        logger.error("請提供 --csv_file 或於 backend/analytics/outputs/test_data 放置測試 CSV")
        return 1
    csv_path = str(csv_file) if hasattr(csv_file, "resolve") else csv_file
    logger.info("使用測試集：%s（依 mtime 選最新）", csv_path)
    _ensure_golden_rag()
    tester = ModelTester(
        target=args.target,
        positive_party=args.positive_party,
        negative_party=args.negative_party,
    )
    tester.run_benchmark(
        csv_path,
        use_gemini=(args.model != "ollama"),
        output_csv=True,
        max_workers=getattr(args, "workers", 4),
    )
    search_log = OUTPUT_SEARCH_ADDITIONS / "search_additions.csv"
    if search_log.exists():
        logger.info("聯網搜尋新增記錄：%s", search_log)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
