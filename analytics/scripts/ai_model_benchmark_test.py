#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
終極整合版：台灣政治立場分析實驗室（單一檔案）
- 基準測試：no_rag / golden_only / rag_only / rag_golden / agentic，--compare 四配置 + 圖表。
- agentic：LangGraph 五代理人（A 黑話提取 → B RAG 事實 → C Judge → E Critic 閉環），邏輯不破碎、改 prompt 即生效。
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
OUTPUT_SUMMARIES = OUTPUT_DIR / "summaries"
OUTPUT_CHARTS = OUTPUT_DIR / "charts"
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
):
    """建構 LangGraph：extractor → retriever → [Router] → search_agent(查無事實時) | judge → critic → (judge 若 has_error else END)。Search Agent 使用 Gemini 1.5 內建 google_search_retrieval。"""
    if not _HAS_LANGGRAPH or StateGraph is None:
        return None
    has_search = callable(call_llm_search_fn)
    summarize_fn = call_llm_search_fn if has_search else call_llm_fn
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
任務：找出留言針對的目標。背景：當前為台灣「726/823 大罷免」攻防戰（針對國民黨立委）。
1. 主角：留言在針對誰？保留原詞（如：900、吳需要、靈逃、罷免團體）。
2. 語境 vibe：支持我方/支持敵方/攻擊我方/攻擊敵方/反諷。
{ctx_block}留言: "{state['message']}"

只輸出 JSON: {{"entities": ["詞1","詞2"] 或 [], "vibe": "支持我方/支持敵方/攻擊我方/攻擊敵方/反諷"}}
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
        vibe = (res.get("vibe") or res.get("detect_vibe") or "").strip() or ""
        parts = (state.get("thought_parts") or []) + ["[A]Spotter"]
        return {"entities": entities, "thought_parts": parts, "detect_vibe": vibe}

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
        vibe = state.get("detect_vibe") or ""
        feedback_block = f"\n【警告：前次判斷錯誤】：{feedback}\n請根據此指正重新評估。\n" if feedback else ""
        base = f"""
你現在是【國民黨中央黨部】的資深輿情軍師。我們正在應對針對我方立委（如：{target}）的「726/823 大罷免」行動。
你的唯一目標：判斷這則留言對「保住我方席次、打擊敵方聲勢」是有利(POSITIVE)還是不利(NEGATIVE)。
{feedback_block}

【事實定義：誰是敵人】
1. 我方陣營(Ally)：國民黨(KMT)、藍營、藍白、{target}、凌濤、韓國瑜。
2. 敵方陣營(Enemy)：民進黨(DPP)、綠營、青鳥、罷免團體、公民團體、吳思瑤、柯建銘。

【背景事實 (RAG)】
{state['facts']}

【立場判斷憲法 - 嚴格執行】
- 【POSITIVE (支持我方)】：支持國民黨、讚美我方立委、支持反罷免；攻擊/辱罵/詛咒「民進黨、青鳥、罷免團體」(罵敵人=幫我方)；對遭受攻擊的我方立委表達「辛苦了/加油」。
- 【NEGATIVE (支持敵方)】：支持罷免我方立委、支持公民團體；攻擊/辱罵「國民黨、{target}、凌濤、韓國瑜」；讚美/聲援「民進黨、青鳥」。
- 【禁止指令】禁止輸出 NEUTRAL。不論用詞多髒，只要是在罵敵人，標籤就是 POSITIVE。

留言內容："{state['message']}"
語境：{vibe}
"""
        ctx_block = ""
        if state.get("post_context") and state.get("post_context", "").strip():
            ctx_block = f'\n【參考貼文/上下文】\n{state.get("post_context", "").strip()[:1500]}\n\n'
        base = base + ctx_block
        json_tail = '\n只輸出 JSON：{"strategic_impact": "這句話對國民黨的聲勢影響分析", "sentiment": "POSITIVE 或 NEGATIVE"}'
        prompt = base + json_tail
        res = _call_llm(prompt, num_predict=1024)
        sentiment = (res.get("Sentiment") or res.get("sentiment") or res.get("Label") or "NEGATIVE")
        if isinstance(sentiment, str):
            sentiment = sentiment.strip().upper()
        if "POS" in sentiment:
            sentiment = "POSITIVE"
        elif sentiment not in ("POSITIVE", "NEGATIVE"):
            sentiment = "NEGATIVE"
        reasoning = res.get("strategic_impact") or res.get("political_impact") or res.get("impact_analysis") or res.get("Reasoning") or res.get("reasoning") or res.get("Thought") or ""
        parts = (state.get("thought_parts") or []) + [f"[C]{sentiment}"]
        return {"sentiment": sentiment, "reasoning": reasoning, "thought_parts": parts}

    def node_critic(state: dict) -> dict:
        if (state.get("retry_count") or 0) >= max_critic_retries:
            return {"has_error": False}
        prompt = f"""
你是質檢員。檢查軍師的判斷是否符合「政治利害」？
本案背景：針對國民黨立委的 726/823 大罷免案。

留言："{state.get('message', '')}"
事實：{state.get('facts', '')[:600]}
軍師初步判定：{state.get('sentiment', '')}

【糾錯紅線】(立場守護)
- 留言在罵「民進黨/青鳥/罷免團體/公民團體」嗎？如果是，判斷必須是 POSITIVE。若 C 判 NEGATIVE → has_error: true。
- 留言在讚美「罷免團體」或支持「罷免」嗎？如果是，判斷必須是 NEGATIVE。若 C 判 POSITIVE → has_error: true。
- 留言在罵「國民黨/{target}/凌濤/韓國瑜」嗎？如果是，判斷必須是 NEGATIVE。若 C 判 POSITIVE → has_error: true。
- 嚴禁因留言包含辱罵、粗俗言詞而將「攻擊敵方」的判斷改為 NEGATIVE。

若判斷反了，has_error: true 並給出修正建議。否則 has_error: false。
只輸出 JSON: {{"has_error": bool, "feedback": "修正原因"}}
"""
        res = _call_llm(prompt)
        has_err = res.get("has_error") is True or (isinstance(res.get("has_error"), str) and str(res.get("has_error")).lower() == "true")
        feedback = res.get("feedback") or ""
        parts = (state.get("thought_parts") or []) + [f"[E]Err={has_err}"]
        return {
            "has_error": has_err,
            "critic_feedback": feedback,
            "critic_fixed_label": "",
            "retry_count": (state.get("retry_count") or 0) + 1,
            "thought_parts": parts,
        }

    def node_search_agent(state: dict) -> dict:
        entities = state.get("entities") or []
        new_facts = []
        for term in entities[:3]:
            search_prompt = f"請利用聯網功能搜尋：'{term}' 是誰？他在台灣政治屬於哪方陣營？"
            raw = summarize_fn(search_prompt, use_search=True)
            raw_res = raw[0] if isinstance(raw, (tuple, list)) and len(raw) > 0 else raw
            search_text = (raw_res.get("search_result", "") if isinstance(raw_res, dict) else str(raw_res) or "")
            if search_text:
                line = f"【字典】{term} -> 經由聯網搜尋確認屬於 {search_text[:200]}"
                new_facts.append(line)
                add_rag_fn([line])
        combined = state.get("facts") or ""
        if new_facts:
            combined = combined + "\n【搜尋補齊】\n" + "\n".join(new_facts)
        parts = (state.get("thought_parts") or []) + ["[B]Search"]
        return {"facts": combined, "thought_parts": parts}

    workflow = StateGraph(AgentState if _HAS_LANGGRAPH and AgentState is not dict else dict)
    workflow.add_node("extractor", node_extractor)
    workflow.add_node("retriever", node_retriever)
    workflow.add_node("judge", node_judge)
    workflow.add_node("critic", node_critic)
    if has_search:
        workflow.add_node("search_agent", node_search_agent)
        def _route_after_b(state: dict):
            facts_str = (state.get("facts") or "") or ""
            empty = state.get("local_rag_empty") or "查無" in facts_str or "查無資料" in facts_str or "無背景" in facts_str
            if empty and (state.get("entities")):
                return "search_agent"
            return "judge"
        workflow.add_conditional_edges("retriever", _route_after_b, {"search_agent": "search_agent", "judge": "judge"})
        workflow.add_edge("search_agent", "judge")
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


def _maybe_open_chart(chart_path) -> None:
    """若產出圖表路徑存在，依作業系統嘗試開啟。"""
    if not chart_path:
        return
    p = Path(chart_path)
    if not p.exists():
        return
    try:
        import platform
        if platform.system() == "Darwin":
            os.system(f'open "{p}"')
        elif platform.system() == "Windows":
            os.startfile(str(p))
    except Exception as e:
        logger.debug("無法自動開啟圖表: %s", e)


def _find_latest_test_csv(project_root: Path) -> Path:
    """在 backend/analytics/outputs/test_data 下找最新測試 CSV。"""
    search_dir = project_root / "backend" / "analytics" / "outputs" / "test_data"
    if not search_dir.exists():
        return None
    candidates = [f for f in search_dir.rglob("*.csv") if f.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _parse_confidence(s) -> float:
    """將 Confidence 欄位轉為 0~1 數值。"""
    if s is None or s == "":
        return 0.0
    t = str(s).strip().upper()
    if t in ("HIGH", "HIGH."):
        return 0.9
    if t in ("LOW", "LOW."):
        return 0.3
    if t in ("MEDIUM", "MED"):
        return 0.5
    if "%" in t:
        try:
            return float(re.sub(r"[%\s]", "", t)) / 100.0
        except ValueError:
            return 0.0
    try:
        v = float(s)
        return max(0.0, min(1.0, v))
    except (ValueError, TypeError):
        pass
    m = re.search(r"confidence_score[\"']?\s*[:=]\s*(\d+(?:\.\d+)?)", str(s), re.I)
    if m:
        try:
            return max(0.0, min(1.0, float(m.group(1)) / 100.0 if float(m.group(1)) > 1 else float(m.group(1))))
        except ValueError:
            pass
    return 0.0


def _extract_confidence_from_response(obj: dict) -> float:
    """從 Agent D 等回傳的 dict 中取出信心度；缺 key 時用正則從字串撈數字。"""
    if not isinstance(obj, dict):
        return 0.5
    for key in ("confidence_score", "Confidence", "confidence"):
        v = obj.get(key)
        if v is not None:
            c = _parse_confidence(v)
            if c > 0 or v == 0:
                return c
    s = str(obj)
    m = re.search(r"(\d{1,3})(?:\.\d+)?\s*%?", s)
    if m:
        try:
            x = float(m.group(1))
            return max(0.0, min(1.0, x / 100.0 if x > 1 else x))
        except ValueError:
            pass
    return 0.5


def _analyze_result_csv(csv_path: str) -> dict:
    """分析單一結果 CSV，回傳準確率、F1、信心度、延遲等統計。"""
    path = Path(csv_path)
    if not path.exists():
        return {"error": "file not found", "config": path.stem}
    total = 0
    correct = 0
    tp = fp = tn = fn = 0
    confidences = []
    zero_conf_count = 0
    response_secs = []
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                total += 1
                pred = (row.get("預測標籤") or "").strip().upper()
                exp = (row.get("預期標籤") or "").strip().upper()
                is_correct = (row.get("是否正確") or "").strip() in ("是", "1", "True", "TRUE")
                if is_correct or (pred == exp and exp in ("POSITIVE", "NEGATIVE")):
                    correct += 1
                if exp == "POSITIVE" and pred == "POSITIVE":
                    tp += 1
                elif exp == "POSITIVE" and pred == "NEGATIVE":
                    fn += 1
                elif exp == "NEGATIVE" and pred == "POSITIVE":
                    fp += 1
                elif exp == "NEGATIVE" and pred == "NEGATIVE":
                    tn += 1
                c = _parse_confidence(row.get("Confidence"))
                confidences.append(c)
                if c == 0:
                    zero_conf_count += 1
                try:
                    sec = float(row.get("回應時間(秒)", "0").replace(",", "."))
                    response_secs.append(sec)
                except (ValueError, TypeError):
                    pass
    except Exception as e:
        return {"error": str(e), "config": path.stem}
    accuracy = (correct / total * 100) if total else 0.0
    prec_p = (tp / (tp + fp)) if (tp + fp) > 0 else 0.0
    rec_p = (tp / (tp + fn)) if (tp + fn) > 0 else 0.0
    f1_p = 2 * prec_p * rec_p / (prec_p + rec_p) if (prec_p + rec_p) > 0 else 0.0
    prec_n = (tn / (tn + fn)) if (tn + fn) > 0 else 0.0
    rec_n = (tn / (tn + fp)) if (tn + fp) > 0 else 0.0
    f1_n = 2 * prec_n * rec_n / (prec_n + rec_n) if (prec_n + rec_n) > 0 else 0.0
    f1_macro = (f1_p + f1_n) / 2.0
    avg_conf = sum(confidences) / len(confidences) if confidences else 0.0
    zero_conf_ratio = (zero_conf_count / total * 100) if total else 0.0
    sorted_sec = sorted(response_secs) if response_secs else []
    n = len(sorted_sec)
    p50_sec = sorted_sec[n // 2] if n else 0.0
    p95_sec = sorted_sec[int(n * 0.95)] if n and n * 0.95 < n else (sorted_sec[-1] if sorted_sec else 0.0)
    avg_sec = sum(response_secs) / len(response_secs) if response_secs else 0.0
    return {
        "config": path.stem,
        "total": total,
        "correct": correct,
        "accuracy": round(accuracy, 2),
        "precision_positive": round(prec_p, 4),
        "recall_positive": round(rec_p, 4),
        "f1_positive": round(f1_p, 4),
        "precision_negative": round(prec_n, 4),
        "recall_negative": round(rec_n, 4),
        "f1_negative": round(f1_n, 4),
        "f1_macro": round(f1_macro, 4),
        "avg_confidence": round(avg_conf, 4),
        "zero_confidence_ratio": round(zero_conf_ratio, 2),
        "avg_response_sec": round(avg_sec, 2),
        "p50_response_sec": round(p50_sec, 2),
        "p95_response_sec": round(p95_sec, 2),
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
    }


def _report_compare_results(config_paths: dict, model_name: str, output_dir: Path) -> None:
    """彙總四配置結果：印出表格、寫入 summaries/、產出圖表至 charts/。"""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    summaries_dir = OUTPUT_SUMMARIES
    charts_dir = OUTPUT_CHARTS
    summaries_dir.mkdir(parents=True, exist_ok=True)
    charts_dir.mkdir(parents=True, exist_ok=True)
    config_names = ["no_rag", "golden_only", "rag_only", "rag_golden"]
    stats = {}
    for name in config_names:
        path = config_paths.get(name)
        if path and Path(path).exists():
            stats[name] = _analyze_result_csv(path)
        else:
            stats[name] = {"config": name, "error": "no result file", "accuracy": 0.0}
    ts = int(time.time())
    prefix = _benchmark_date_prefix(model_name)
    summary_path_json = summaries_dir / f"{prefix}_Comparison_Summary_v1.json"
    summary_path_csv = summaries_dir / f"{prefix}_Comparison_Summary_v1.csv"
    with open(summary_path_json, "w", encoding="utf-8") as f:
        json.dump({"model": model_name, "timestamp": ts, "configs": stats}, f, ensure_ascii=False, indent=2)
    rows = []
    for name in config_names:
        s = stats.get(name, {})
        if "error" in s and s.get("error") != "file not found":
            continue
        rows.append({
            "config": name,
            "total": s.get("total", 0),
            "correct": s.get("correct", 0),
            "accuracy": s.get("accuracy", 0),
            "f1_macro": s.get("f1_macro", 0),
            "f1_positive": s.get("f1_positive", 0),
            "f1_negative": s.get("f1_negative", 0),
            "precision_positive": s.get("precision_positive", 0),
            "recall_positive": s.get("recall_positive", 0),
            "precision_negative": s.get("precision_negative", 0),
            "recall_negative": s.get("recall_negative", 0),
            "avg_confidence": s.get("avg_confidence", 0),
            "zero_conf_ratio": s.get("zero_confidence_ratio", 0),
            "avg_response_sec": s.get("avg_response_sec", 0),
            "p95_response_sec": s.get("p95_response_sec", 0),
            "tp": s.get("tp", 0), "fp": s.get("fp", 0), "tn": s.get("tn", 0), "fn": s.get("fn", 0),
        })
    if rows:
        with open(summary_path_csv, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    logger.info("摘要已寫入：%s、%s", summary_path_json, summary_path_csv)
    print("\n" + "=" * 80)
    print("四配置比較統計（優化系統用）")
    print("=" * 80)
    print(f"{'配置':<14} {'準確率%':>8} {'F1(macro)':>10} {'F1(P)':>8} {'F1(N)':>8} {'平均信心':>8} {'信心=0%':>8} {'平均回應(秒)':>12} {'P95(秒)':>8}")
    print("-" * 80)
    for name in config_names:
        s = stats.get(name, {})
        if "error" in s:
            print(f"{name:<14} (無資料: {s.get('error', '')})")
            continue
        print(f"{name:<14} {s.get('accuracy', 0):>8.2f} {s.get('f1_macro', 0):>10.4f} {s.get('f1_positive', 0):>8.4f} {s.get('f1_negative', 0):>8.4f} {s.get('avg_confidence', 0):>8.2%} {s.get('zero_confidence_ratio', 0):>7.1f}% {s.get('avg_response_sec', 0):>12.2f} {s.get('p95_response_sec', 0):>8.2f}")
    print("-" * 80)
    print("混淆矩陣 (TP/FP/TN/FN)：")
    for name in config_names:
        s = stats.get(name, {})
        if "tp" in s:
            print(f"  {name}: TP={s['tp']} FP={s['fp']} TN={s['tn']} FN={s['fn']}")
    print("=" * 80 + "\n")
    chart_path = _plot_compare_charts(stats, charts_dir, model_name, ts)
    return chart_path


def _plot_compare_charts(stats: dict, output_dir: Path, model_name: str, ts: int):
    """產出準確率、F1、回應時間比較圖。回傳圖表路徑或 None。"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "SimHei", "SimSun", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False
    except ImportError:
        logger.warning("未安裝 matplotlib，跳過圖表產出")
        return None
    config_names = [k for k in ["no_rag", "golden_only", "rag_only", "rag_golden"] if k in stats and "error" not in stats[k]]
    if not config_names:
        return None
    labels_cn = {"no_rag": "無RAG", "golden_only": "僅Golden RAG", "rag_only": "僅RAG", "rag_golden": "雙重RAG"}
    x = [labels_cn.get(n, n) for n in config_names]
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(2, 2, figsize=(12, 10))
    acc = [stats[n].get("accuracy", 0) for n in config_names]
    axes[0, 0].bar(x, acc, color=["#2ecc71", "#3498db", "#9b59b6", "#e74c3c"], edgecolor="black", linewidth=0.5)
    axes[0, 0].set_ylabel("準確率 (%)")
    axes[0, 0].set_title("各配置準確率")
    axes[0, 0].set_ylim(0, 105)
    for i, v in enumerate(acc):
        axes[0, 0].text(i, v + 1, f"{v:.1f}%", ha="center", fontsize=9)
    f1m = [stats[n].get("f1_macro", 0) for n in config_names]
    axes[0, 1].bar(x, f1m, color=["#2ecc71", "#3498db", "#9b59b6", "#e74c3c"], edgecolor="black", linewidth=0.5)
    axes[0, 1].set_ylabel("F1 (macro)")
    axes[0, 1].set_title("各配置 F1 (macro)")
    axes[0, 1].set_ylim(0, 1.05)
    for i, v in enumerate(f1m):
        axes[0, 1].text(i, v + 0.02, f"{v:.3f}", ha="center", fontsize=9)
    avg_sec = [stats[n].get("avg_response_sec", 0) for n in config_names]
    axes[1, 0].bar(x, avg_sec, color=["#2ecc71", "#3498db", "#9b59b6", "#e74c3c"], edgecolor="black", linewidth=0.5)
    axes[1, 0].set_ylabel("平均回應時間 (秒)")
    axes[1, 0].set_title("各配置平均回應時間")
    for i, v in enumerate(avg_sec):
        axes[1, 0].text(i, v + 0.2, f"{v:.1f}s", ha="center", fontsize=9)
    conf = [stats[n].get("avg_confidence", 0) * 100 for n in config_names]
    axes[1, 1].bar(x, conf, color=["#2ecc71", "#3498db", "#9b59b6", "#e74c3c"], edgecolor="black", linewidth=0.5)
    axes[1, 1].set_ylabel("平均信心 (%)")
    axes[1, 1].set_title("各配置平均信心度")
    axes[1, 1].set_ylim(0, 105)
    for i, v in enumerate(conf):
        axes[1, 1].text(i, v + 1, f"{v:.0f}%", ha="center", fontsize=9)
    prefix = _benchmark_date_prefix(model_name)
    plt.suptitle(f"基準比較 — 模型: {model_name} | {ts}")
    plt.tight_layout()
    chart_path = out_dir / f"{prefix}_Comparison_Summary_v1.png"
    plt.savefig(chart_path, dpi=150, bbox_inches="tight")
    plt.close()
    logger.info("圖表已寫入：%s", chart_path)
    return chart_path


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
        use_rag: bool = False,
        use_golden_rag: bool = False,
        golden_rag_collection_name: str = None,
        rag_collection_name: str = None,
        create_if_not_exists: bool = False,
        use_agentic_pipeline: bool = False,
    ):
        self.target = target or TARGET
        self.positive_party = positive_party or POSITIVE_PARTY
        self.negative_party = negative_party or NEGATIVE_PARTY
        self.use_rag = use_rag
        self.use_golden_rag = use_golden_rag
        self.golden_rag_collection_name = golden_rag_collection_name or GOLDEN_COLLECTION_NAME
        self.rag_collection_name = rag_collection_name or DEFAULT_RAG_COLLECTION_NAME
        self.create_if_not_exists = create_if_not_exists
        self.use_agentic_pipeline = use_agentic_pipeline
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
        """自我進化 RAG：將黃金格式條目寫入 Golden ChromaDB。entries 為【字典】key -> value 字串列表。"""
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
            value = m.group(2).strip() if m else (line.split("->", 1)[-1].strip() if "->" in line else "")
            docs.append(line)
            metas.append({"keyword": keyword, "value": value, "category": "dictionary", "source": "self_evolve"})
            ids.append(str(uuid.uuid4()))
        if not docs:
            return 0
        try:
            self.golden_rag_collection.add(documents=docs, metadatas=metas, ids=ids)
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

    def run_agentic_pipeline(self, case: dict, use_gemini: bool) -> tuple:
        """五代理人流程：優先使用本檔 LangGraph 閉環，否則走線性 fallback。回傳 (pred, confidence, thought, total_sec)。"""
        message = (case.get("message") or case.get("留言內容") or case.get("原始留言") or "").strip()
        post_context = (case.get("post_context") or case.get("上下文") or case.get("原文") or case.get("父留言") or "").strip()
        def _call_ollama(prompt: str, **kwargs):
            return self.call_ollama_model(prompt, **kwargs)

        call_fn = self.call_gemini_model if use_gemini else _call_ollama
        get_facts_fn = lambda msg, entities: self._get_rag_hybrid(msg, entities)
        add_rag_fn = (lambda entries: self.add_to_golden_rag(entries)) if (self.use_golden_rag and os.getenv("SELF_EVOLVE_RAG", "").strip().lower() in ("1", "true", "yes")) else (lambda entries: None)
        call_llm_search_fn = self.call_gemini_model
        graph = _build_stance_graph(
            self.target,
            self.positive_party,
            self.negative_party,
            call_fn,
            get_facts_fn,
            max_critic_retries=1,
            add_to_golden_rag_fn=add_rag_fn,
            call_llm_search_fn=call_llm_search_fn,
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

    def _config_suffix(self) -> str:
        if self.use_agentic_pipeline:
            return "agentic"
        if not self.use_rag and not self.use_golden_rag:
            return "no_rag"
        if self.use_rag and self.use_golden_rag:
            return "rag_golden"
        if self.use_golden_rag:
            return "golden_only"
        return "rag_only"

    def run_benchmark(self, csv_path: str, use_gemini: bool = True, output_csv: bool = True, output_config_name: str = None, model_label: str = None, max_workers: int = 4) -> str:
        cases = self.load_test_cases_from_csv(csv_path)
        if not cases:
            logger.warning("無測試案例：%s", csv_path)
            return ""
        suffix = output_config_name or self._config_suffix()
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

        def _run_non_agentic(i: int, case: dict) -> tuple:
            call_fn = self.call_gemini_model if use_gemini else self.call_ollama_model
            prompt = self.build_prompt(case)
            res, duration, success, err = call_fn(prompt)
            pred = (res.get("Sentiment") or res.get("Label") or res.get("Sentiment_Label") or "")
            if isinstance(pred, str):
                pred = pred.strip().upper()
            exp = (case.get("expected_label") or "").strip().upper()
            if pred not in ("POSITIVE", "NEGATIVE"):
                pred = ""
            is_correct = "是" if (pred == exp and exp) else "否"
            return (i, {
                "用戶名稱": case.get("用戶名稱", ""),
                "留言內容": case.get("message", ""),
                "預期標籤": exp,
                "預測標籤": pred,
                "Confidence": res.get("Confidence", 0.0),
                "Thought": res.get("Thought", ""),
                "是否正確": is_correct,
                "回應時間(秒)": f"{duration:.2f}",
            })

        rows = [None] * n_cases
        if self.use_agentic_pipeline:
            with ThreadPoolExecutor(max_workers=workers) as executor:
                futures = {executor.submit(_run_agentic, i, case): i for i, case in enumerate(cases)}
                done = 0
                for future in as_completed(futures):
                    idx, row = future.result()
                    rows[idx] = row
                    done += 1
                    if done % 20 == 0 or done == n_cases:
                        logger.info("已處理 %d / %d (agentic, workers=%d)", done, n_cases, workers)
        else:
            with ThreadPoolExecutor(max_workers=workers) as executor:
                futures = {executor.submit(_run_non_agentic, i, case): i for i, case in enumerate(cases)}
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


def run_gemini_comparison(args) -> None:
    """跑四種配置比較（無 RAG / 僅 Golden / 僅 RAG / 雙重 RAG），模型依 args.model 決定；結束後彙總統計並產出圖表。"""
    use_ollama = (getattr(args, "model", "") or "").lower() == "ollama"
    model_label = "ollama" if use_ollama else "gemini"
    csv_file = getattr(args, "csv_file", None) or _find_latest_test_csv(REPO_ROOT)
    if not csv_file or not Path(csv_file).exists():
        csv_file = _find_latest_test_csv(REPO_ROOT)
    if not csv_file:
        logger.error("找不到測試 CSV，請指定 --csv_file 或於 backend/analytics/outputs/test_data 放置 CSV")
        return
    csv_path = str(csv_file) if hasattr(csv_file, "resolve") else csv_file
    logger.info("使用測試集：%s", csv_path)
    configs = [
        {"name": "no_rag", "use_rag": False, "use_golden_rag": False},
        {"name": "golden_only", "use_rag": False, "use_golden_rag": True},
        {"name": "rag_only", "use_rag": True, "use_golden_rag": False},
        {"name": "rag_golden", "use_rag": True, "use_golden_rag": True},
    ]
    result_paths = {}
    for cfg in configs:
        logger.info("執行配置：%s", cfg["name"])
        tester = ModelTester(
            target=getattr(args, "target", TARGET),
            positive_party=getattr(args, "positive_party", POSITIVE_PARTY),
            negative_party=getattr(args, "negative_party", NEGATIVE_PARTY),
            use_rag=cfg["use_rag"],
            use_golden_rag=cfg["use_golden_rag"],
            golden_rag_collection_name=GOLDEN_COLLECTION_NAME,
        )
        out_path = tester.run_benchmark(csv_path, use_gemini=not use_ollama, output_csv=True, output_config_name=cfg["name"], model_label=model_label)
        if out_path:
            result_paths[cfg["name"]] = out_path
        del tester
        import gc
        gc.collect()
        time.sleep(1)
    if result_paths:
        chart_path = _report_compare_results(result_paths, model_label, OUTPUT_DIR)
        _maybe_open_chart(chart_path)


def _find_latest_result_per_config(output_dir: Path) -> dict:
    """在 experiments/ 與 output_dir 下依配置名找各配置最新一份結果 CSV。"""
    found = {}
    for name in ["no_rag", "golden_only", "rag_only", "rag_golden"]:
        candidates = []
        for base in (OUTPUT_EXPERIMENTS, Path(output_dir)):
            if not base.exists():
                continue
            candidates.extend(base.glob(f"*_{name}.csv"))
            candidates.extend(base.glob(f"detailed_results_{name}_*.csv"))
        if candidates:
            found[name] = str(max(candidates, key=lambda p: p.stat().st_mtime))
    return found


def main():
    import argparse
    parser = argparse.ArgumentParser(description="台灣政治立場分析實驗室（單檔：基準測試 + agentic 五代理人）")
    parser.add_argument("--msg", type=str, help="單則留言快速測試（走 agentic + Ollama）")
    parser.add_argument("--config", default="agentic", help="單次執行配置：no_rag, golden_only, rag_only, rag_golden, agentic(五代理人)")
    parser.add_argument("--compare", action="store_true", help="一次跑四種配置比較")
    parser.add_argument("--report-only", action="store_true", help="僅依現有結果產出統計與圖表（不跑測試）")
    parser.add_argument("--model", default="ollama", choices=["gemini", "ollama"], help="推論模型")
    parser.add_argument("--csv_file", default=None, help="測試 CSV 路徑（預設為 outputs/test_data 下最新）")
    parser.add_argument("--workers", type=int, default=6, help="並行數（預設 4，加速 benchmark）")
    parser.add_argument("--target", default=TARGET)
    parser.add_argument("--positive_party", default=POSITIVE_PARTY)
    parser.add_argument("--negative_party", default=NEGATIVE_PARTY)
    args = parser.parse_args()

    if getattr(args, "msg", None):
        _ensure_golden_rag()
        tester = ModelTester(use_golden_rag=True, use_agentic_pipeline=True)
        pred, confidence, thought, duration = tester.run_agentic_pipeline({"message": args.msg}, use_gemini=False)
        print(json.dumps({"sentiment": pred, "confidence": confidence, "thought": thought, "duration_sec": round(duration, 2)}, ensure_ascii=False, indent=2))
        return 0

    if getattr(args, "report_only", False):
        paths = _find_latest_result_per_config(OUTPUT_DIR)
        if not paths:
            logger.error("找不到任何 detailed_results_<config>_*.csv，請先執行 --compare")
            return 1
        model_label = (getattr(args, "model", "") or "ollama").lower()
        _report_compare_results(paths, model_label, OUTPUT_DIR)
        return 0

    if getattr(args, "compare", False):
        _ensure_golden_rag()
        run_gemini_comparison(args)
        return 0

    csv_file = args.csv_file or _find_latest_test_csv(REPO_ROOT)
    if not csv_file:
        logger.error("請提供 --csv_file 或於 backend/analytics/outputs/test_data 放置測試 CSV")
        return 1
    csv_path = str(csv_file) if hasattr(csv_file, "resolve") else csv_file
    logger.info("使用測試集：%s（依 mtime 選最新）", csv_path)
    use_agentic = args.config == "agentic"
    use_rag = args.config in ("rag_only", "rag_golden") or use_agentic
    use_golden = args.config in ("golden_only", "rag_golden") or use_agentic
    if use_golden:
        _ensure_golden_rag()
    tester = ModelTester(
        target=args.target,
        positive_party=args.positive_party,
        negative_party=args.negative_party,
        use_rag=use_rag,
        use_golden_rag=use_golden,
        use_agentic_pipeline=use_agentic,
    )
    tester.run_benchmark(
        csv_path,
        use_gemini=(args.model != "ollama"),
        output_csv=True,
        output_config_name=args.config,
        max_workers=getattr(args, "workers", 4),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
