#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FB Modularity 計算模組（各立委獨立建圖，嚴格情感策略）
含 Louvain 無標籤自動分群 + 群組成分分析 + 自動生成 README.md

================================================================================
📋 整體邏輯流程（FB 版與 PTT 版的核心差異）
================================================================================

【FB vs PTT 差異對照】

  PTT 版：
    - 立委無帳號 → sudo node（虛擬，完全不進圖）
    - 邊：comment_author → post_author（留言者回覆發文者）

  FB 版（本模組）：
    - 立委有真實 FB 帳號 → 真實節點，進圖、參與 Q 計算
    - 立委節點的情感標籤固定為 POSITIVE（立委本人支持自己）
    - 建邊邏輯：
        有上文用戶 → 留言者 ──→ 上文用戶（直接回覆另一用戶）
        無上文用戶 → 留言者 ──→ 立委節點（回覆立委貼文/直接留言）

【資料來源】（單一檔案）
  - backend/backups/labeled/fb/{立委}.json
      每筆為該立委貼文底下的留言：標題（立委貼文）、留言內容、用戶、情感標籤（該用戶）、上文用戶
      亦支援巢狀「留言情感」舊格式（與扁平列並存時一併聚合情感）

【建圖邏輯】
  Step 1：有向圖
    有上文用戶：用戶 ──→ 上文用戶
    無上文用戶：用戶 ──→ 立委節點
    嚴格策略：兩端都必須有 POSITIVE/NEGATIVE 標籤才建邊
    立委節點標籤固定為 POSITIVE

  Step 2：無向化
    w_undirected(u,v) = w(u→v) + w(v→u)

  Step 3：移除孤立點

【情感標籤】
  - 與建圖同一檔：每列「情感標籤」對應「用戶」，多筆時多數決，平局 NEGATIVE
  - 立委節點固定 POSITIVE（不從檔案讀）

【輸出】
  - Excel：五個工作表（同 PTT 版四個 + 新增立委互動明細）
  - README.md：與 Excel 同資料夾，固定命名 README_FB_Modularity.md

================================================================================
🔧 使用方式
================================================================================

  cd backend
  python -m analytics.modularit_eigenvactor.fb_modularity_full
  python -m analytics.modularit_eigenvactor.fb_modularity_full --targets 丁學忠 牛煦庭
  python -m analytics.modularit_eigenvactor.fb_modularity_full --data-dir backups/labeled/fb
  python -m analytics.modularit_eigenvactor.fb_modularity_full --output outputs/modularity/fb_results.xlsx
"""

import argparse
import json
import logging
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Tuple, Optional

try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False

try:
    import networkx as nx
except Exception as e:
    raise RuntimeError("需要安裝 networkx：pip install networkx") from e

try:
    import community as community_louvain
    LOUVAIN_AVAILABLE = True
except ImportError:
    try:
        from community import community_louvain
        LOUVAIN_AVAILABLE = True
    except ImportError:
        LOUVAIN_AVAILABLE = False

# ── 路徑設定 ──────────────────────────────────────────────────────────────────
_current_file  = Path(__file__).resolve()
_project_root  = _current_file.parent.parent.parent.parent
FB_LABELED_BACKUP_DIR = _project_root / "backend" / "backups" / "labeled" / "fb"
DEFAULT_OUTPUT        = "D:/GitHub/social-media-analize/backend/analytics/outputs/modularity/fb_modularity_results.xlsx"

logger = logging.getLogger(__name__)

# ── 常數 ──────────────────────────────────────────────────────────────────────
VALID_SENTIMENTS  = {"POSITIVE", "NEGATIVE"}
MIN_NODES_FOR_Q   = 3
THRESHOLD_SUPPORT = 0.70
THRESHOLD_OPPOSE  = 0.30

# 立委節點的標記前綴（避免與同名用戶衝突）
LEGISLATOR_NODE_PREFIX = "__legislator__"


# ══════════════════════════════════════════════════════════════════════════════
# 工具函式
# ══════════════════════════════════════════════════════════════════════════════

def _normalize_fb_user(name: str) -> str:
    """
    FB 用戶名正規化：只去除前後空格，保留原始大小寫與中文。
    不做小寫轉換（FB 用戶名如「賴王育」「Tom Wang」需保留原樣）。
    """
    if not name or not isinstance(name, str):
        return ""
    return name.strip()


def _legislator_node_id(legislator: str) -> str:
    """產生立委節點的唯一 ID，避免與同名用戶碰撞。"""
    return f"{LEGISLATOR_NODE_PREFIX}{legislator}"


def _aggregate_sentiment(labels: List[str]) -> str:
    """
    多筆 Gemini 標籤 → 多數決聚合。
    只計算 POSITIVE / NEGATIVE，忽略 NEUTRAL。
    平局給 NEGATIVE（保守估計）。
    回傳 "POSITIVE" / "NEGATIVE" / "UNKNOWN"
    """
    counts = Counter(s for s in labels if s in VALID_SENTIMENTS)
    if not counts:
        return "UNKNOWN"
    top = counts.most_common()
    if len(top) >= 2 and top[0][1] == top[1][1]:
        return "NEGATIVE"
    return top[0][0]


def _classify_cluster(pos: int, neg: int) -> str:
    """
    四段式群組定性（對稱）：
      >= 70% POSITIVE → 支持同溫層
      30–70%          → 混戰區
      <= 30% POSITIVE → 反對同溫層
    """
    total = pos + neg
    if total == 0:
        return "無標籤"
    ratio = pos / total
    if ratio >= THRESHOLD_SUPPORT:
        return "支持同溫層"
    if ratio <= THRESHOLD_OPPOSE:
        return "反對同溫層"
    return "混戰區"


def _run_louvain(graph: nx.Graph) -> Optional[Dict[str, int]]:
    """執行 Louvain 分群，回傳 {節點: cluster_id} 或 None。"""
    if not LOUVAIN_AVAILABLE:
        return None
    if graph.number_of_nodes() < 2 or graph.number_of_edges() == 0:
        return None
    try:
        return community_louvain.best_partition(graph, weight="weight", random_state=42)
    except Exception as e:
        logger.warning(f"Louvain 分群失敗：{e}")
        return None


def _md_path_from_excel(excel_path: str) -> str:
    return str(Path(excel_path).parent / "README_FB_Modularity.md")


# ══════════════════════════════════════════════════════════════════════════════
# Louvain 結果分析
# ══════════════════════════════════════════════════════════════════════════════

def analyze_louvain_partition(
    partition:       Dict[str, int],
    node_sentiments: Dict[str, str],
    graph:           nx.Graph,
    label:           str = "全圖",
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    if not partition:
        return [], {}

    clusters: Dict[int, List[str]] = defaultdict(list)
    for node, cid in partition.items():
        clusters[cid].append(node)

    cluster_rows       = []
    n_support_clusters = 0
    n_oppose_clusters  = 0
    n_battleground     = 0

    for cid, nodes in sorted(clusters.items(), key=lambda x: -len(x[1])):
        # 排除立委節點，不計入群組成員比例
        user_nodes = [n for n in nodes if not n.startswith(LEGISLATOR_NODE_PREFIX)]
        leg_count  = len(nodes) - len(user_nodes)
        pos = sum(1 for n in user_nodes if node_sentiments.get(n) == "POSITIVE")
        neg = sum(1 for n in user_nodes if node_sentiments.get(n) == "NEGATIVE")
        unk = len(user_nodes) - pos - neg

        attr      = _classify_cluster(pos, neg)
        pos_ratio = round(pos / (pos + neg), 4) if (pos + neg) > 0 else None

        intra_weight = sum(
            graph[u][v].get("weight", 1)
            for u in nodes for v in nodes
            if graph.has_edge(u, v) and u < v
        )

        cluster_rows.append({
            "分析範圍":     label,
            "群組ID":       cid,
            "群組人數":     len(user_nodes),
            "立委節點數":   leg_count,
            "支持者人數":   pos,
            "反對者人數":   neg,
            "無標籤人數":   unk,
            "支持者佔比":   pos_ratio,
            "群組屬性":     attr,
            "群內互動強度": intra_weight,
            "成員列表":     ",".join(sorted(user_nodes)),
        })

        if attr == "支持同溫層":   n_support_clusters += 1
        elif attr == "反對同溫層": n_oppose_clusters  += 1
        else:                      n_battleground     += 1

    try:
        partition_sets = [set(nodes) for nodes in clusters.values() if nodes]
        louvain_q = nx.community.modularity(graph, partition_sets, weight="weight")
    except Exception:
        louvain_q = None

    summary = {
        f"{label}_Louvain_Q":       round(louvain_q, 6) if louvain_q is not None else None,
        f"{label}_群組總數":         len(clusters),
        f"{label}_支持同溫層群組數": n_support_clusters,
        f"{label}_反對同溫層群組數": n_oppose_clusters,
        f"{label}_混戰區群組數":     n_battleground,
    }
    _q_log = f"{louvain_q:.4f}" if louvain_q is not None else "N/A"
    logger.info(
        f"  [{label}] Louvain: {len(clusters)} 群，Q={_q_log}，"
        f"支持={n_support_clusters} 反對={n_oppose_clusters} 混戰={n_battleground}"
    )
    return cluster_rows, summary


# ══════════════════════════════════════════════════════════════════════════════
# 核心類別
# ══════════════════════════════════════════════════════════════════════════════

class FBModularityAnalyzer:
    """
    FB Modularity 計算器。

    各立委獨立建圖流程：
      1. 讀取單一檔 backups/labeled/fb/{立委}.json（留言列 + 情感，只讀一次）
      2. 嚴格策略建圖：
           有上文用戶 → 留言者 → 上文用戶
           無上文用戶 → 留言者 → 立委節點（POSITIVE）
      3. 整體 Q + 正/負子圖 Q
      4. Louvain 模式 A（無標籤全圖）
      5. Louvain 模式 B（正/負子圖，排除立委節點）
    """

    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else FB_LABELED_BACKUP_DIR

    def _load_fb_labeled_bundle(self, legislator: str) -> Tuple[Dict[str, str], List[Dict[str, Any]]]:
        """
        從 backups/labeled/fb/{立委}.json 讀取一次：聚合每位用戶情感 + 回傳留言列供建圖。
        扁平列：用戶、情感標籤、上文用戶；巢狀：留言情感（可選）。
        """
        f = self.data_dir / f"{legislator}.json"
        if not f.exists():
            logger.warning(f"[{legislator}] 找不到標註資料：{f}")
            return {}, []

        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            logger.error(f"[{legislator}] 讀取標註檔失敗：{e}")
            return {}, []

        if not isinstance(data, list):
            data = [data] if data else []

        raw_labels: Dict[str, List[str]] = defaultdict(list)
        for r in data:
            if not isinstance(r, dict):
                continue
            nested = r.get("留言情感")
            if isinstance(nested, list):
                pa = _normalize_fb_user(r.get("post_author") or r.get("用戶") or "")
                label_pa = (r.get("情感標籤") or "").strip().upper()
                if pa and label_pa:
                    raw_labels[pa].append(label_pa)
                for c in nested:
                    if not isinstance(c, dict):
                        continue
                    user = _normalize_fb_user(c.get("用戶") or c.get("使用者") or "")
                    label = (c.get("情感標籤") or "").strip().upper()
                    if user and label:
                        raw_labels[user].append(label)
            else:
                user = _normalize_fb_user(r.get("用戶") or r.get("使用者") or "")
                label = (r.get("情感標籤") or "").strip().upper()
                if user and label:
                    raw_labels[user].append(label)

        result: Dict[str, str] = {}
        for user, labels in raw_labels.items():
            agg = _aggregate_sentiment(labels)
            if agg != "UNKNOWN":
                result[user] = agg

        n_pos = sum(1 for s in result.values() if s == "POSITIVE")
        n_neg = sum(1 for s in result.values() if s == "NEGATIVE")
        logger.info(
            f"[{legislator}] 標註檔 {len(data)} 列，{len(result)} 位有效情感（P={n_pos} N={n_neg}）"
        )
        return result, data

    # ── 建圖（FB 嚴格策略）──────────────────────────────────────────────────

    def _build_graph_strict(
        self,
        records:         List[Dict[str, Any]],
        node_sentiments: Dict[str, str],
        legislator:      str,
    ) -> Tuple[nx.Graph, Dict[str, str], Dict[str, Any]]:
        """
        FB 嚴格策略建圖：

          有上文用戶 → commenter ──→ upstream_user
          無上文用戶 → commenter ──→ legislator_node（固定 POSITIVE）

        嚴格策略：兩端都有 P/N 標籤才建邊。立委節點固定算 POSITIVE。
        """
        leg_node_id = _legislator_node_id(legislator)

        # 建立含立委節點的情感字典（不修改原始 dict）
        sents_with_leg = dict(node_sentiments)
        sents_with_leg[leg_node_id] = "POSITIVE"

        digraph = nx.DiGraph()
        skipped_no_sentiment  = 0
        skipped_self_loop     = 0
        total_records         = 0
        legislator_direct     = 0
        user_to_user          = 0

        for r in records:
            total_records += 1

            commenter_raw = (r.get("用戶") or "").strip()
            commenter = _normalize_fb_user(commenter_raw)
            if not commenter:
                skipped_no_sentiment += 1
                continue

            # 決定目標端：有上文用戶 → 連上文；否則連立委節點
            up = r.get("上文用戶")
            if up is None or (isinstance(up, str) and not up.strip()):
                target = leg_node_id
            else:
                target = _normalize_fb_user(str(up).strip())
                if not target:
                    target = leg_node_id

            # 自環過濾
            if commenter == target:
                skipped_self_loop += 1
                continue

            # 嚴格策略
            if commenter not in sents_with_leg or target not in sents_with_leg:
                skipped_no_sentiment += 1
                continue

            if digraph.has_edge(commenter, target):
                digraph[commenter][target]["weight"] += 1
            else:
                digraph.add_edge(commenter, target, weight=1)

            if target == leg_node_id:
                legislator_direct += 1
            else:
                user_to_user += 1

        # 有向 → 無向
        graph = nx.Graph()
        for u, v, d in digraph.edges(data=True):
            w = d.get("weight", 1)
            if graph.has_edge(u, v):
                graph[u][v]["weight"] += w
            else:
                graph.add_edge(u, v, weight=w)
        graph.add_nodes_from(digraph.nodes())

        # 移除孤立點
        isolates = list(nx.isolates(graph))
        graph.remove_nodes_from(isolates)

        active_nodes = set(graph.nodes())
        active_sents = {u: s for u, s in sents_with_leg.items() if u in active_nodes}

        user_nodes    = [n for n in active_nodes if not n.startswith(LEGISLATOR_NODE_PREFIX)]
        leg_in_graph  = leg_node_id in active_nodes

        stats = {
            "legislator":              legislator,
            "leg_node_id":             leg_node_id,
            "leg_in_graph":            leg_in_graph,
            "total_records":           total_records,
            "skipped_self_loop":       skipped_self_loop,
            "skipped_no_sentiment":    skipped_no_sentiment,
            "legislator_direct_edges": legislator_direct,
            "user_to_user_edges":      user_to_user,
            "nodes_total":             len(user_nodes),
            "nodes_with_legislator":   graph.number_of_nodes(),
            "edges_total":             graph.number_of_edges(),
            "nodes_positive":          sum(1 for n in user_nodes if active_sents.get(n) == "POSITIVE"),
            "nodes_negative":          sum(1 for n in user_nodes if active_sents.get(n) == "NEGATIVE"),
            "isolates_removed":        len(isolates),
        }
        logger.info(
            f"[{legislator}] 建圖：{stats['nodes_with_legislator']} 節點（含立委={leg_in_graph}），"
            f"{stats['edges_total']} 邊，→立委={legislator_direct} 用戶間={user_to_user}，"
            f"P={stats['nodes_positive']} N={stats['nodes_negative']}"
        )
        return graph, active_sents, stats

    # ── 單一立委分析 ──────────────────────────────────────────────────────────

    def analyze_legislator(self, legislator: str) -> Optional[Dict[str, Any]]:
        """對單一立委執行完整分析流程。"""
        logger.info(f"\n{'='*60}\n[{legislator}] 開始分析\n{'='*60}")

        node_sentiments, records = self._load_fb_labeled_bundle(legislator)
        if not node_sentiments:
            logger.warning(f"[{legislator}] 無有效情感標籤，跳過")
            return None
        if not records:
            logger.warning(f"[{legislator}] 標註檔為空，跳過")
            return None

        graph, active_sents, build_stats = self._build_graph_strict(
            records, node_sentiments, legislator
        )

        if build_stats["nodes_total"] < MIN_NODES_FOR_Q or graph.number_of_edges() == 0:
            logger.warning(f"[{legislator}] 圖太小，跳過")
            return None

        # Q 值計算
        from analytics.modularit_eigenvactor.yt_modularity_full import YouTubeModularityAnalyzerFull

        q_overall, density, lcr, _, edge_dist = (
            YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
                graph, active_sents, sentiment_filter=None
            )
        )
        q_pos, _, _, _, _ = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
            graph, active_sents, sentiment_filter="POSITIVE"
        )
        q_neg, _, _, _, _ = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
            graph, active_sents, sentiment_filter="NEGATIVE"
        )

        # Louvain 模式 A
        louvain_rows_a  = []
        louvain_summary = {}
        partition_a = _run_louvain(graph)
        if partition_a is not None:
            rows_a, summary_a = analyze_louvain_partition(
                partition_a, active_sents, graph, label="全圖無標籤"
            )
            louvain_rows_a  = [{"立委": legislator, **row} for row in rows_a]
            louvain_summary.update(summary_a)

        # Louvain 模式 B（排除立委節點）
        louvain_rows_b = []
        partition_pos  = None
        partition_neg  = None
        leg_node_id    = build_stats["leg_node_id"]

        pos_nodes = {
            n for n, s in active_sents.items()
            if s == "POSITIVE" and not n.startswith(LEGISLATOR_NODE_PREFIX)
        }
        g_pos = graph.subgraph(pos_nodes).copy()
        g_pos.remove_nodes_from(list(nx.isolates(g_pos)))
        if g_pos.number_of_edges() > 0:
            partition_pos = _run_louvain(g_pos)
        if partition_pos:
            rows_b_pos, summary_b_pos = analyze_louvain_partition(
                partition_pos, active_sents, g_pos, label="正面子圖"
            )
            louvain_rows_b += [{"立委": legislator, **row} for row in rows_b_pos]
            louvain_summary.update(summary_b_pos)

        neg_nodes = {
            n for n, s in active_sents.items()
            if s == "NEGATIVE" and not n.startswith(LEGISLATOR_NODE_PREFIX)
        }
        g_neg = graph.subgraph(neg_nodes).copy()
        g_neg.remove_nodes_from(list(nx.isolates(g_neg)))
        if g_neg.number_of_edges() > 0:
            partition_neg = _run_louvain(g_neg)
        if partition_neg:
            rows_b_neg, summary_b_neg = analyze_louvain_partition(
                partition_neg, active_sents, g_neg, label="負面子圖"
            )
            louvain_rows_b += [{"立委": legislator, **row} for row in rows_b_neg]
            louvain_summary.update(summary_b_neg)

        # 節點明細
        node_rows = []
        for node in graph.nodes():
            is_leg = node.startswith(LEGISLATOR_NODE_PREFIX)
            sent   = active_sents.get(node, "UNKNOWN")
            cid_a  = partition_a.get(node) if partition_a else None
            cid_b  = None
            if not is_leg:
                if sent == "POSITIVE" and partition_pos:
                    cid_b = partition_pos.get(node)
                elif sent == "NEGATIVE" and partition_neg:
                    cid_b = partition_neg.get(node)
            node_rows.append({
                "立委":         legislator,
                "用戶":         legislator if is_leg else node,
                "是否立委節點": is_leg,
                "情感標籤":     sent,
                "全圖分群ID":   cid_a,
                "陣營內分群ID": cid_b,
                "節點度數":     graph.degree(node, weight="weight"),
            })

        # 立委互動明細（Sheet 5，FB 新增）
        leg_interaction_rows = []
        if leg_node_id in graph.nodes():
            for neighbor in graph.neighbors(leg_node_id):
                if neighbor.startswith(LEGISLATOR_NODE_PREFIX):
                    continue
                w = graph[leg_node_id][neighbor].get("weight", 1)
                leg_interaction_rows.append({
                    "立委":       legislator,
                    "用戶":       neighbor,
                    "情感標籤":   active_sents.get(neighbor, "UNKNOWN"),
                    "互動次數":   w,
                    "全圖分群ID": partition_a.get(neighbor) if partition_a else None,
                })

        total_weight = sum(d.get("weight", 1) for _, _, d in graph.edges(data=True))
        logger.info(f"[{legislator}] Q={q_overall:.6f} Q+={q_pos:.6f} Q-={q_neg:.6f}")

        return {
            "legislator":                  legislator,
            "modularity":                  q_overall,
            "modularity_positive":         q_pos,
            "modularity_negative":         q_neg,
            "modularity_no_filter":        q_overall,
            "num_nodes":                   build_stats["nodes_total"],
            "num_nodes_with_leg":          build_stats["nodes_with_legislator"],
            "num_edges":                   graph.number_of_edges(),
            "total_weight_m":              total_weight,
            "matrix_density":              density,
            "matrix_density_no_filter":    density,
            "edge_distribution":           edge_dist,
            "edge_distribution_no_filter": edge_dist,
            "louvain_summary":             louvain_summary,
            "node_sentiments":             active_sents,
            "node_sentiments_no_filter":   active_sents,
            "build_stats":                 build_stats,
            "_louvain_rows_a":             louvain_rows_a,
            "_louvain_rows_b":             louvain_rows_b,
            "_node_rows":                  node_rows,
            "_leg_interaction_rows":       leg_interaction_rows,
            "reply_graph":                 graph,
            "reply_graph_no_filter":       graph,
            "communities":                 {},
            "communities_no_filter":       {},
            "spam_stats": {
                "total_comments":            len(records),
                "valid_comments":            len(records),
                "total_replies":             0,
                "valid_replies":             0,
                "total_users":               build_stats["nodes_total"],
                "valid_users":               build_stats["nodes_total"],
                "filtered_users":            0,
                "filtered_similar_comments": 0,
            },
        }

    # ── 批次分析 ──────────────────────────────────────────────────────────────

    def analyze_all_legislators(
        self,
        targets: Optional[List[str]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        if not self.data_dir.exists():
            logger.error(f"標註資料目錄不存在：{self.data_dir}")
            return {}

        legislators = targets if targets else [f.stem for f in sorted(self.data_dir.glob("*.json"))]
        logger.info(f"共 {len(legislators)} 位立委待分析")

        results: Dict[str, Dict[str, Any]] = {}
        for leg in legislators:
            res = self.analyze_legislator(leg)
            if res is not None:
                results[leg] = res
            else:
                logger.warning(f"[{leg}] 分析失敗或資料不足，已跳過")

        logger.info(f"分析完成：{len(results)}/{len(legislators)} 位立委有效")
        return results


# ══════════════════════════════════════════════════════════════════════════════
# Excel 輸出（五個工作表）
# ══════════════════════════════════════════════════════════════════════════════

def save_to_excel(results: Dict[str, Dict[str, Any]], output_path: str) -> None:
    """
    五個工作表：
      Sheet 1：立委Q值摘要
      Sheet 2：Louvain全圖分群明細（模式 A）
      Sheet 3：陣營內部分群明細（模式 B）
      Sheet 4：節點明細
      Sheet 5：立委互動明細（FB 新增）
    """
    if not PANDAS_AVAILABLE:
        raise RuntimeError("需要安裝 pandas：pip install pandas")
    try:
        import openpyxl  # noqa
    except ImportError:
        raise RuntimeError("需要安裝 openpyxl：pip install openpyxl")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    summary_rows = []
    for leg, r in results.items():
        bs = r.get("build_stats",       {})
        ed = r.get("edge_distribution", {})
        ls = r.get("louvain_summary",   {})
        summary_rows.append({
            "立委":                  leg,
            "整體對立度Q":            round(r.get("modularity",          0), 6),
            "支持者內部分化Q":         round(r.get("modularity_positive", 0), 6),
            "反對者內部分化Q":         round(r.get("modularity_negative", 0), 6),
            "全圖Louvain_Q":          ls.get("全圖無標籤_Louvain_Q"),
            "全圖自動分群數":           ls.get("全圖無標籤_群組總數"),
            "全圖支持同溫層群數":       ls.get("全圖無標籤_支持同溫層群組數"),
            "全圖反對同溫層群數":       ls.get("全圖無標籤_反對同溫層群組數"),
            "全圖混戰區群數":           ls.get("全圖無標籤_混戰區群組數"),
            "正面子圖Louvain_Q":       ls.get("正面子圖_Louvain_Q"),
            "正面子圖分群數":           ls.get("正面子圖_群組總數"),
            "負面子圖Louvain_Q":       ls.get("負面子圖_Louvain_Q"),
            "負面子圖分群數":           ls.get("負面子圖_群組總數"),
            "參與用戶數":              r.get("num_nodes",      0),
            "互動對數":               r.get("num_edges",      0),
            "總互動次數m":             r.get("total_weight_m", 0),
            "網路緊密度":              round(r.get("matrix_density", 0), 6),
            "支持者人數":              bs.get("nodes_positive",          0),
            "反對者人數":              bs.get("nodes_negative",          0),
            "直接回覆立委次數":         bs.get("legislator_direct_edges", 0),
            "用戶間回覆次數":           bs.get("user_to_user_edges",      0),
            "支持者內部互動":           ed.get("positive_internal",       0),
            "反對者內部互動":           ed.get("negative_internal",       0),
            "跨立場交鋒互動":           ed.get("cross_community",         0),
            "原始抓取筆數":             bs.get("total_records",           0),
            "丟棄_無情感標籤":          bs.get("skipped_no_sentiment",    0),
            "丟棄_自環":               bs.get("skipped_self_loop",       0),
            "移除孤立點數":             bs.get("isolates_removed",        0),
        })

    df1 = (
        pd.DataFrame(summary_rows)
        .sort_values("整體對立度Q", ascending=False)
        .reset_index(drop=True)
    )

    rows_a = []
    for r in results.values():
        rows_a.extend(r.get("_louvain_rows_a", []))
    df2 = pd.DataFrame(rows_a) if rows_a else pd.DataFrame()

    rows_b = []
    for r in results.values():
        rows_b.extend(r.get("_louvain_rows_b", []))
    df3 = pd.DataFrame(rows_b) if rows_b else pd.DataFrame()

    node_rows = []
    for r in results.values():
        node_rows.extend(r.get("_node_rows", []))
    df4 = pd.DataFrame(node_rows) if node_rows else pd.DataFrame()

    leg_rows = []
    for r in results.values():
        leg_rows.extend(r.get("_leg_interaction_rows", []))
    df5 = (
        pd.DataFrame(leg_rows).sort_values(["立委", "互動次數"], ascending=[True, False])
        if leg_rows else pd.DataFrame()
    )

    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        df1.to_excel(writer, sheet_name="立委Q值摘要",         index=False)
        if not df2.empty:
            df2.to_excel(writer, sheet_name="Louvain全圖分群明細", index=False)
        if not df3.empty:
            df3.to_excel(writer, sheet_name="陣營內部分群明細",    index=False)
        if not df4.empty:
            df4.to_excel(writer, sheet_name="節點明細",            index=False)
        if not df5.empty:
            df5.to_excel(writer, sheet_name="立委互動明細",         index=False)

    logger.info(f"Excel 已輸出：{out}")
    print(f"\n[OK] Excel 已儲存至：{out}")


# ══════════════════════════════════════════════════════════════════════════════
# README.md 自動生成
# ══════════════════════════════════════════════════════════════════════════════

def generate_readme(results: Dict[str, Dict[str, Any]], md_path: str) -> None:
    out = Path(md_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    run_time      = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    n_legs        = len(results)
    leg_names     = "、".join(sorted(results.keys()))
    total_users   = sum(r.get("num_nodes",  0) for r in results.values())
    total_edges   = sum(r.get("num_edges",  0) for r in results.values())
    total_records = sum(
        r.get("build_stats", {}).get("total_records", 0) for r in results.values()
    )

    summary_rows = []
    for leg, r in sorted(results.items(), key=lambda x: x[1].get("modularity", 0), reverse=True):
        ls  = r.get("louvain_summary", {})
        q   = r.get("modularity", 0)
        bs  = r.get("build_stats", {})
        n_c = ls.get("全圖無標籤_群組總數",       "N/A")
        n_s = ls.get("全圖無標籤_支持同溫層群組數", "N/A")
        n_o = ls.get("全圖無標籤_反對同溫層群組數", "N/A")
        n_b = ls.get("全圖無標籤_混戰區群組數",    "N/A")
        summary_rows.append(
            f"| {leg} | {q:+.4f} | {r.get('num_nodes',0)} "
            f"| {n_c} | {n_s} | {n_o} | {n_b} "
            f"| {bs.get('legislator_direct_edges',0)} | {bs.get('user_to_user_edges',0)} |"
        )
    summary_table = "\n".join(summary_rows)

    md = f"""# FB Modularity 分析結果說明

> **執行時間**：{run_time}
> **分析立委**：{n_legs} 位（{leg_names}）
> **原始留言筆數**：{total_records:,}
> **有效節點（用戶）數**：{total_users:,}（不含立委節點）
> **有效邊（互動對）數**：{total_edges:,}

---

## 目錄

1. [分析概述](#分析概述)
2. [FB 與 PTT 版本差異](#fb-與-ptt-版本差異)
3. [名詞定義](#名詞定義)
4. [建圖邏輯](#建圖邏輯)
5. [Q 值公式與解讀](#q-值公式與解讀)
6. [Louvain 算法說明](#louvain-算法說明)
7. [Excel 欄位定義](#excel-欄位定義)
8. [本次執行結果摘要](#本次執行結果摘要)

---

## 分析概述

本模組針對立委 Facebook 帳號下的留言，建立**用戶回覆網路圖**並計算 Modularity Q 值，
衡量討論社群的「正反對立程度」與「內部分化程度」。
與 PTT 版本不同，FB 立委擁有真實帳號，因此立委本身作為節點進入圖中。

---

## FB 與 PTT 版本差異

| 項目 | PTT 版 | FB 版（本模組）|
|------|--------|---------------|
| 立委節點 | 虛擬 sudo node，不進圖 | 真實節點，進圖、情感固定 POSITIVE |
| 建邊邏輯 | comment_author → post_author | 有上文 → 上文用戶；無上文 → 立委節點 |
| 用戶名格式 | PTT ID（小寫英數）| FB 真實姓名（保留大小寫與中文）|
| 用戶名 normalize | 小寫 + 去括號 | 只 strip 空格 |
| 情感標籤與留言列來源 | labeled/ptt/{{立委}}.json | backups/labeled/fb/{{立委}}.json（單檔）|
| 輸出工作表 | 4 個 | 5 個（新增「立委互動明細」）|

---

## 名詞定義

| 名詞 | 定義 |
|------|------|
| **立委節點** | 立委本人的 FB 帳號節點；情感固定 POSITIVE；節點 ID 格式為 `__legislator__{{立委名}}` |
| **用戶節點** | 在立委貼文下留言的一般 FB 用戶 |
| **直接回覆立委** | 留言的「上文用戶」欄位為空，視為直接回覆立委貼文 |
| **用戶間回覆** | 留言的「上文用戶」欄位有值，建立用戶 → 上文用戶的邊 |
| **POSITIVE（支持者）** | Gemini 判斷：該用戶對此立委持支持/正面立場 |
| **NEGATIVE（反對者）** | Gemini 判斷：該用戶對此立委持反對/負面立場（含支持罷免）|
| **嚴格策略** | 邊的兩端都必須有 P/N 標籤才建邊；立委節點固定算 POSITIVE |
| **孤立點** | 無邊連接的節點，建圖後移除 |
| **支持同溫層群組** | Louvain 群組中支持者佔比 ≥ 70%（排除立委節點）|
| **反對同溫層群組** | Louvain 群組中支持者佔比 ≤ 30% |
| **混戰區群組** | 支持者佔比 30%–70% |

---

## 建圖邏輯

```
【Step 1：有向圖】

  規則一（有上文用戶）：
    留言者 A ──→ 上文用戶 B
    （A 直接回覆了 B 的留言）

  規則二（無上文用戶）：
    留言者 A ──→ 立委節點
    （A 在貼文下直接留言，視為回覆立委）

  嚴格策略（兩個條件同時滿足）：
    1. 留言者在 Gemini 標籤中有 POSITIVE 或 NEGATIVE
    2. 目標（上文用戶 或 立委節點）有 POSITIVE 或 NEGATIVE
       — 立委節點固定視為 POSITIVE

  丟棄條件：
    - 留言者欄位為空
    - 自環（留言者 == 目標）
    - 任一端無情感標籤

  邊權重：兩人之間的回覆次數（有向圖累加）

【Step 2：無向化】
  w_undirected(u,v) = w(u→v) + w(v→u)

【Step 3：清理】
  移除孤立點
```

---

## Q 值公式與解讀

### 整體對立 Q（標籤劃分法）

$$Q = \\frac{{1}}{{2m}} \\sum_{{ij}} \\Bigl[ A_{{ij}} - \\frac{{k_i k_j}}{{2m}} \\Bigr] \\cdot \\delta(c_i, c_j)$$

社群劃分：POSITIVE 用戶集（**含立委節點**）/ NEGATIVE 用戶集 / 其他

| Q 值 | 意義 |
|------|------|
| > 0.4 | 強烈同溫層效應，支持者與反對者各自抱團 |
| 0.2–0.4 | 中度分化 |
| 0–0.2 | 低度分化，正反混雜 |
| < 0 | 混戰（跨立場互動多於同立場）|

**注意**：立委節點屬於 POSITIVE 社群，其與反對者之間的邊會計入跨立場互動，
因此 FB 的整體 Q 值通常比 PTT 版偏低。

### 正/負面內部分化 Q

排除立委節點後，對純支持者子圖 / 純反對者子圖各自跑 Louvain 計算。

---

## Louvain 算法說明

### 模式 A：無標籤全圖自動分群

含立委節點的完整圖 → Louvain 分群 → 反推各群標籤比例
計算群組成分比例時**排除立委節點**（立委節點不影響定性）。

### 模式 B：先分正負陣營再各自分群

**排除立委節點**後，分別對純支持者、純反對者子圖跑 Louvain。

### 群組定性規則

```
支持者佔比 = 支持者人數 / (支持者 + 反對者)  ← 排除立委節點

≥ 70%   → 支持同溫層
30–70%  → 混戰區
≤ 30%   → 反對同溫層
```

---

## Excel 欄位定義

### Sheet 1：立委Q值摘要

| 欄位 | 說明 | 範圍 |
|------|------|------|
| 整體對立度Q | 含立委節點的全圖 Q | −1 ~ 1 |
| 支持者內部分化Q | 純支持者子圖（排除立委節點）Louvain Q | 0 ~ 1 |
| 反對者內部分化Q | 純反對者子圖 Louvain Q | 0 ~ 1 |
| 直接回覆立委次數 | 有效建邊中，目標為立委節點的邊數 | 正整數 |
| 用戶間回覆次數 | 有效建邊中，用戶 → 用戶的邊數 | 正整數 |
| 其餘欄位 | 同 PTT 版定義 | — |

### Sheet 2：Louvain全圖分群明細（模式 A）

同 PTT 版，新增「立委節點數」欄位（0 或 1）。
「群組人數」不含立委節點。

### Sheet 3：陣營內部分群明細（模式 B）

同 PTT 版，立委節點不納入子圖。

### Sheet 4：節點明細

同 PTT 版，新增「是否立委節點」欄位（True/False）。

### Sheet 5：立委互動明細（FB 新增）

| 欄位 | 說明 |
|------|------|
| 立委 | 立委姓名 |
| 用戶 | 直接連向立委節點的用戶名稱 |
| 情感標籤 | POSITIVE / NEGATIVE |
| 互動次數 | 該用戶與立委節點的無向邊權重 |
| 全圖分群ID | 該用戶在模式 A 中的群組 ID |

---

## 本次執行結果摘要

| 立委 | 整體對立Q | 用戶數 | 自動群數 | 支持同溫層 | 反對同溫層 | 混戰區 | →立委次數 | 用戶間次數 |
|------|:---------:|:------:|:--------:|:---------:|:---------:|:------:|:---------:|:---------:|
{summary_table}

---

*本文件由 `fb_modularity_full.py` 自動生成，每次執行後自動覆蓋更新。*
*群組定性門檻：支持 ≥70%、反對 ≤30%、其餘混戰區。立委節點計算群組成分時排除。*
*情感聚合：多數決，平局給 NEGATIVE。立委節點固定 POSITIVE。*
"""

    out.write_text(md, encoding="utf-8")
    logger.info(f"README 已輸出：{out}")
    print(f"[OK] README 已儲存至：{out}")


# ══════════════════════════════════════════════════════════════════════════════
# CLI 入口
# ══════════════════════════════════════════════════════════════════════════════

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="FB Modularity 分析（各立委獨立建圖，真實立委節點，含 Louvain 分群）"
    )
    p.add_argument("--targets", nargs="+", default=None)
    p.add_argument(
        "--data-dir",
        default=None,
        help="已標註 FB JSON 目錄（預設 backend/backups/labeled/fb）",
    )
    p.add_argument("--sentiment-dir", default=None, help=argparse.SUPPRESS)
    p.add_argument("--backup-dir", default=None, help=argparse.SUPPRESS)
    p.add_argument("--output", default=DEFAULT_OUTPUT)
    return p.parse_args()


def main() -> None:
    import sys, io
    if sys.platform == "win32":
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    if not LOUVAIN_AVAILABLE:
        print("[WARNING] python-louvain 未安裝，Louvain 分群功能停用。")
        print("          請執行：pip install python-louvain")

    args = parse_args()

    def _resolve(path_str):
        if path_str is None:
            return None
        p = Path(path_str)
        return p if p.is_absolute() else _project_root / p

    data_dir = _resolve(args.data_dir)
    if data_dir is None and getattr(args, "sentiment_dir", None):
        data_dir = _resolve(args.sentiment_dir)
    analyzer = FBModularityAnalyzer(data_dir=data_dir)

    print("\n" + "=" * 60)
    print("FB Modularity 分析（各立委獨立建圖 + Louvain 分群）")
    print("=" * 60)

    results = analyzer.analyze_all_legislators(args.targets)
    if not results:
        print("\n[ERROR] 無任何有效分析結果")
        return

    print(f"\n成功分析 {len(results)} 位立委：")
    print(f"{'立委':<10} {'對立度Q':>10} {'全圖群數':>8} {'用戶數':>6} {'→立委':>6} {'用戶間':>6}")
    print("-" * 54)
    for leg, r in sorted(results.items(), key=lambda x: x[1].get("modularity", 0), reverse=True):
        bs  = r.get("build_stats", {})
        n_c = r.get("louvain_summary", {}).get("全圖無標籤_群組總數", "-")
        print(
            f"{leg:<10} "
            f"{r.get('modularity', 0):>+10.6f} "
            f"{str(n_c):>8} "
            f"{r.get('num_nodes', 0):>6} "
            f"{bs.get('legislator_direct_edges', 0):>6} "
            f"{bs.get('user_to_user_edges', 0):>6}"
        )

    if PANDAS_AVAILABLE:
        save_to_excel(results, args.output)
    else:
        print("\n[INFO] 請安裝 pandas、openpyxl 以輸出 Excel")

    md_path = _md_path_from_excel(args.output)
    generate_readme(results, md_path)


if __name__ == "__main__":
    import sys
    backend_dir = _project_root / "backend"
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    main()      