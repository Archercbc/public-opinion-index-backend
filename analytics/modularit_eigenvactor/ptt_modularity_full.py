#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PTT Modularity 計算模組（各立委獨立建圖，嚴格情感策略）
含 Louvain 無標籤自動分群 + 群組成分分析 + 自動生成 README.md

================================================================================
📋 整體邏輯流程
================================================================================

【資料來源】
  - 原始爬蟲：backend/backups/data/ptt/legislator/{立委}.json
      欄位：post_id, post_author, comment_author, comment_content, comment_tag ...
  - Gemini 情感標籤：backend/labeled/ptt/{立委}.json
      巢狀（每篇一筆）：post_author + 頂層「情感標籤」＝發文者；
      「留言情感」陣列內每筆：使用者、情感標籤（POSITIVE/NEGATIVE/NEUTRAL）
      舊版扁平：頂層 使用者 + 情感標籤（仍支援）
  - （可選／預留）留言地理與選區：爬蟲 enrich 後之 ip城市、ip行政區（見 crawler/ptt_enrich_ip.py）；
      與 backend/legislators_info/legislators_district.json（立委→縣市→選區→鄉鎮區）併用，
      可延伸統計「該立委相關留言集中於哪些行政區／是否在選區內」。

【設計原則】
  1. 各立委獨立建圖：只讀該立委的 0215 標籤，不跨立委混用
  2. 嚴格策略：邊的兩端都必須有明確情感標籤（POSITIVE 或 NEGATIVE）才納入
  3. sudo node：虛擬立委節點只用於識別資料歸屬，不參與建圖與 Q 計算
  4. 情感聚合：同一用戶有多筆留言時，取多數決（平局給 NEGATIVE）

【Louvain 分群模式】
  模式 A（無標籤自動分群）：
    - 忽略情感標籤，直接對完整圖跑 Louvain
    - 分群後再用 Gemini 標籤反推每群的支持/反對比例
    - 四段式群組定性（對稱設計）：
        >= 70% POSITIVE → 支持同溫層
        50–70% POSITIVE → 混戰區（偏支持）
        30–50% POSITIVE → 混戰區（偏反對）
        <= 30% POSITIVE → 反對同溫層

  模式 B（先分正負再各自 Louvain）：
    - 先用 Gemini 標籤篩出純支持者子圖、純反對者子圖
    - 各自跑 Louvain，觀察各陣營的內部小圈圈

【Q 值計算】
  整體對立 Q（路徑 B 標籤劃分法）：
    Q = (1/2m) * Σ [A_ij - k_i*k_j/2m] * δ(c_i, c_j)
    社群劃分 = {POSITIVE 節點集合, NEGATIVE 節點集合, 其他}
    Q 高 → 正反雙方各聚一塊（同溫層），Q 低/負 → 混戰

【輸出】
  - Excel：四個工作表（立委摘要、全圖Louvain明細、陣營內部Louvain明細、節點明細）
  - README.md：與 Excel 同一資料夾，固定命名 README_PTT_Modularity.md

================================================================================
🔧 使用方式
================================================================================

  cd backend
  python -m analytics.modularit_eigenvactor.ptt_modularity_full
  python -m analytics.modularit_eigenvactor.ptt_modularity_full --targets 江啟臣 牛煦庭
  python -m analytics.modularit_eigenvactor.ptt_modularity_full --output outputs/modularity/ptt_results.xlsx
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
    import community as community_louvain   # python-louvain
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
PTT_BACKUP_DIR = _project_root / "backend" / "backups" / "data" / "ptt"
DATA_0215_PTT  = _project_root / "backend" / "labeled" / "ptt"
# 立委選區鄉鎮列表（與留言 ip行政區 對照用；預留地理集中度分析）
LEGISLATORS_DISTRICT_JSON = (
    _project_root / "backend" / "legislators_info" / "legislators_district.json"
)
DEFAULT_OUTPUT = "D:/GitHub/social-media-analize/backend/analytics/outputs/modularity/ptt_modularity_results.xlsx"

logger = logging.getLogger(__name__)

# ── 常數 ──────────────────────────────────────────────────────────────────────
VALID_SENTIMENTS = {"POSITIVE", "NEGATIVE"}
MIN_NODES_FOR_Q  = 3

# 群組定性門檻（對稱設計）
# 支持者佔比 (pos / (pos + neg))：
#   >= 0.70 → 支持同溫層
#   0.50 ~ 0.70 → 混戰區（偏支持）
#   0.30 ~ 0.50 → 混戰區（偏反對）
#   <= 0.30 → 反對同溫層
THRESHOLD_SUPPORT = 0.70
THRESHOLD_OPPOSE  = 0.30   # 對稱：1 - THRESHOLD_SUPPORT


# ══════════════════════════════════════════════════════════════════════════════
# 工具函式
# ══════════════════════════════════════════════════════════════════════════════

def _normalize_author(author: str) -> str:
    """
    統一化 PTT 帳號格式。
    發文者常見格式：'nightwing (夏日浮雲)' → 'nightwing'
    留言者通常已是純 id。
    統一小寫，避免大小寫不一致導致 Gemini 標籤找不到對應。
    """
    if not author or not isinstance(author, str):
        return ""
    s = author.strip()
    m = re.match(r"^([^\s\(]+)", s)
    return m.group(1).lower() if m else s.lower()


def _aggregate_sentiment(labels: List[str]) -> str:
    """
    同一用戶多筆 Gemini 標籤 → 多數決聚合。
    只計算 POSITIVE / NEGATIVE，忽略 NEUTRAL。
    平局時保守給 NEGATIVE（避免高估支持度）。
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
    四段式群組定性（對稱設計）：
      支持者佔比 = pos / (pos + neg)，忽略無標籤用戶

      >= 70%       → 支持同溫層
      50% ~ 70%    → 混戰區（偏支持）
      30% ~ 50%    → 混戰區（偏反對）
      <= 30%       → 反對同溫層

    「混戰區（偏支持）」與「混戰區（偏反對）」在 Excel 中都顯示為「混戰區」，
    但 pos_ratio 欄位可進一步區分。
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
    """執行 Louvain 分群，回傳 {節點: cluster_id} 或 None（套件未安裝/圖太小）。"""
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
    """從 Excel 路徑推導 README.md 路徑（同資料夾，固定檔名）。"""
    return str(Path(excel_path).parent / "README_PTT_Modularity.md")


# ══════════════════════════════════════════════════════════════════════════════
# Louvain 結果分析
# ══════════════════════════════════════════════════════════════════════════════

def analyze_louvain_partition(
    partition:       Dict[str, int],
    node_sentiments: Dict[str, str],
    graph:           nx.Graph,
    label:           str = "全圖",
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    分析 Louvain 分群結果。
    回傳：
      - cluster_rows: 每個群組一行的明細（供 Excel Sheet 2/3）
      - summary:      摘要統計 key-value（攤平進 Sheet 1）
    """
    if not partition:
        return [], {}

    # cluster_id → [節點列表]，按人數降序排列
    clusters: Dict[int, List[str]] = defaultdict(list)
    for node, cid in partition.items():
        clusters[cid].append(node)

    cluster_rows       = []
    n_support_clusters = 0
    n_oppose_clusters  = 0
    n_battleground     = 0

    for cid, nodes in sorted(clusters.items(), key=lambda x: -len(x[1])):
        pos = sum(1 for n in nodes if node_sentiments.get(n) == "POSITIVE")
        neg = sum(1 for n in nodes if node_sentiments.get(n) == "NEGATIVE")
        unk = len(nodes) - pos - neg
        attr     = _classify_cluster(pos, neg)
        pos_ratio = round(pos / (pos + neg), 4) if (pos + neg) > 0 else None

        # 群內所有邊的權重總和（互動強度）
        intra_weight = sum(
            graph[u][v].get("weight", 1)
            for u in nodes for v in nodes
            if graph.has_edge(u, v) and u < v
        )

        cluster_rows.append({
            "分析範圍":     label,
            "群組ID":       cid,
            "群組人數":     len(nodes),
            "支持者人數":   pos,
            "反對者人數":   neg,
            "無標籤人數":   unk,
            "支持者佔比":   pos_ratio,
            "群組屬性":     attr,
            "群內互動強度": intra_weight,
            "成員列表":     ",".join(sorted(nodes)),
        })

        if attr == "支持同溫層":   n_support_clusters += 1
        elif attr == "反對同溫層": n_oppose_clusters  += 1
        else:                      n_battleground     += 1

    # Louvain Q（NetworkX 內建公式）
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
        f"  [{label}] Louvain: {len(clusters)} 群，"
        f"Q={_q_log}，"
        f"支持同溫層={n_support_clusters} 反對同溫層={n_oppose_clusters} 混戰區={n_battleground}"
    )
    return cluster_rows, summary


# ══════════════════════════════════════════════════════════════════════════════
# 核心類別
# ══════════════════════════════════════════════════════════════════════════════

class PTTModularityAnalyzer:
    """
    PTT Modularity 計算器。

    各立委獨立建圖流程：
      1. 讀取該立委的 Gemini 情感標籤（0215 JSON）
      2. 讀取該立委的原始爬蟲資料（backup JSON）
      3. 嚴格策略建圖（兩端都有 P/N 標籤才建邊）
      4. 整體 Q（標籤劃分法）+ 正/負子圖 Q（Louvain 內部分化）
      5. Louvain 模式 A：無標籤全圖分群 → 群組成分分析
      6. Louvain 模式 B：正面 / 負面子圖各自 Louvain
    """

    def __init__(
        self,
        backup_dir:    Optional[Path] = None,
        sentiment_dir: Optional[Path] = None,
    ) -> None:
        self.backup_dir    = Path(backup_dir)    if backup_dir    else PTT_BACKUP_DIR
        self.sentiment_dir = Path(sentiment_dir) if sentiment_dir else DATA_0215_PTT

    # ── 情感標籤載入 ──────────────────────────────────────────────────────────

    def _load_gemini_sentiments(self, legislator: str) -> Dict[str, str]:
        """
        讀取單一立委的 Gemini 情感標籤。

        巢狀格式（每元素為一篇）：post_author 對應頂層「情感標籤」；
        「留言情感」內為該篇留言者之「使用者」「情感標籤」。
        扁平格式：頂層「使用者」「情感標籤」（舊檔相容）。

        回傳：{正規化用戶名: "POSITIVE"/"NEGATIVE"}（已多數決聚合，排除 UNKNOWN）
        """
        f = self.sentiment_dir / f"{legislator}.json"
        if not f.exists():
            logger.warning(f"[{legislator}] 找不到 Gemini 標籤檔：{f}")
            return {}

        raw_labels: Dict[str, List[str]] = defaultdict(list)
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                data = [data] if data else []
            for r in data:
                if not isinstance(r, dict):
                    continue
                nested = r.get("留言情感")
                if isinstance(nested, list):
                    pa = _normalize_author(r.get("post_author") or "")
                    label_pa = (r.get("情感標籤") or "").strip().upper()
                    if pa and label_pa:
                        raw_labels[pa].append(label_pa)
                    for c in nested:
                        if not isinstance(c, dict):
                            continue
                        user = _normalize_author(c.get("使用者") or "")
                        label = (c.get("情感標籤") or "").strip().upper()
                        if user and label:
                            raw_labels[user].append(label)
                else:
                    user = _normalize_author(r.get("使用者") or "")
                    label = (r.get("情感標籤") or "").strip().upper()
                    if user and label:
                        raw_labels[user].append(label)
        except Exception as e:
            logger.error(f"[{legislator}] 讀取 Gemini 標籤失敗：{e}")
            return {}

        result: Dict[str, str] = {}
        for user, labels in raw_labels.items():
            agg = _aggregate_sentiment(labels)
            if agg != "UNKNOWN":
                result[user] = agg

        n_pos = sum(1 for s in result.values() if s == "POSITIVE")
        n_neg = sum(1 for s in result.values() if s == "NEGATIVE")
        logger.info(f"[{legislator}] Gemini 標籤：{len(result)} 位有效（P={n_pos} N={n_neg}）")
        return result

    # ── 原始資料載入 ──────────────────────────────────────────────────────────

    def _load_raw_records(self, legislator: str) -> List[Dict[str, Any]]:
        """讀取單一立委的原始爬蟲 JSON，回傳 flat 記錄列表。"""
        data_dir = self.backup_dir / "legislator"
        f = data_dir / f"{legislator}.json"
        if not f.exists():
            logger.warning(f"[{legislator}] 找不到原始資料：{f}")
            return []
        try:
            data    = json.loads(f.read_text(encoding="utf-8"))
            records = data if isinstance(data, list) else ([data] if data else [])
            logger.info(f"[{legislator}] 原始資料：{len(records)} 筆")
            return records
        except Exception as e:
            logger.error(f"[{legislator}] 讀取原始資料失敗：{e}")
            return []

    # ── 建圖（嚴格策略）──────────────────────────────────────────────────────

    def _build_graph_strict(
        self,
        records:         List[Dict[str, Any]],
        node_sentiments: Dict[str, str],
        legislator:      str,
    ) -> Tuple[nx.Graph, Dict[str, str], Dict[str, Any]]:
        """
        嚴格策略建圖：
          - 邊的兩端都必須有 POSITIVE/NEGATIVE 標籤才納入
          - 有向圖 → 無向圖（對稱化累加權重）
          - 移除孤立點
        回傳：(graph, active_sentiments, build_stats)
        """
        digraph = nx.DiGraph()
        skipped_no_sentiment = 0
        skipped_self_loop    = 0
        total_records        = 0

        for r in records:
            total_records += 1
            pa_raw = (r.get("post_author")    or "").strip()
            ca_raw = (r.get("comment_author") or "").strip()
            pa = _normalize_author(pa_raw)
            ca = _normalize_author(ca_raw)

            if not pa or not ca:
                skipped_no_sentiment += 1
                continue
            if ca == pa:
                skipped_self_loop += 1
                continue
            # 嚴格策略：兩端都必須有 P/N 標籤
            if ca not in node_sentiments or pa not in node_sentiments:
                skipped_no_sentiment += 1
                continue

            if digraph.has_edge(ca, pa):
                digraph[ca][pa]["weight"] += 1
            else:
                digraph.add_edge(ca, pa, weight=1)

        # 有向 → 無向（對稱化）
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
        active_sents = {u: s for u, s in node_sentiments.items() if u in active_nodes}

        stats = {
            "legislator":           legislator,
            "total_records":        total_records,
            "skipped_self_loop":    skipped_self_loop,
            "skipped_no_sentiment": skipped_no_sentiment,
            "nodes_total":          graph.number_of_nodes(),
            "edges_total":          graph.number_of_edges(),
            "nodes_positive":       sum(1 for s in active_sents.values() if s == "POSITIVE"),
            "nodes_negative":       sum(1 for s in active_sents.values() if s == "NEGATIVE"),
            "isolates_removed":     len(isolates),
        }
        logger.info(
            f"[{legislator}] 建圖完成：{stats['nodes_total']} 節點，{stats['edges_total']} 邊，"
            f"P={stats['nodes_positive']} N={stats['nodes_negative']}，"
            f"跳過={skipped_no_sentiment + skipped_self_loop}"
        )
        return graph, active_sents, stats

    # ── 單一立委分析 ──────────────────────────────────────────────────────────

    def analyze_legislator(self, legislator: str) -> Optional[Dict[str, Any]]:
        """
        對單一立委執行完整分析流程：
          1. 整體對立 Q + 正/負子圖 Q（標籤劃分法）
          2. Louvain 模式 A：無標籤全圖分群 + 群組成分分析
          3. Louvain 模式 B：正面/負面子圖各自 Louvain
        """
        logger.info(f"\n{'='*60}\n[{legislator}] 開始分析\n{'='*60}")

        # Step 1：載入資料
        node_sentiments = self._load_gemini_sentiments(legislator)
        if not node_sentiments:
            logger.warning(f"[{legislator}] 無有效情感標籤，跳過")
            return None

        records = self._load_raw_records(legislator)
        if not records:
            logger.warning(f"[{legislator}] 無原始資料，跳過")
            return None

        # Step 2：建圖
        graph, active_sents, build_stats = self._build_graph_strict(
            records, node_sentiments, legislator
        )
        if graph.number_of_nodes() < MIN_NODES_FOR_Q or graph.number_of_edges() == 0:
            logger.warning(f"[{legislator}] 圖太小，跳過")
            return None

        # Step 3：整體 Q 值（標籤劃分法）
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

        # Step 4：Louvain 模式 A（無標籤全圖）
        louvain_rows_a  = []
        louvain_summary = {}
        partition_a = _run_louvain(graph)
        if partition_a is not None:
            rows_a, summary_a = analyze_louvain_partition(
                partition_a, active_sents, graph, label="全圖無標籤"
            )
            louvain_rows_a  = [{"立委": legislator, **row} for row in rows_a]
            louvain_summary.update(summary_a)

        # Step 5：Louvain 模式 B（正/負子圖）
        louvain_rows_b = []
        partition_pos  = None
        partition_neg  = None

        pos_nodes = {n for n, s in active_sents.items() if s == "POSITIVE"}
        g_pos     = graph.subgraph(pos_nodes).copy()
        g_pos.remove_nodes_from(list(nx.isolates(g_pos)))
        if g_pos.number_of_edges() > 0:
            partition_pos = _run_louvain(g_pos)
        if partition_pos:
            rows_b_pos, summary_b_pos = analyze_louvain_partition(
                partition_pos, active_sents, g_pos, label="正面子圖"
            )
            louvain_rows_b += [{"立委": legislator, **row} for row in rows_b_pos]
            louvain_summary.update(summary_b_pos)

        neg_nodes = {n for n, s in active_sents.items() if s == "NEGATIVE"}
        g_neg     = graph.subgraph(neg_nodes).copy()
        g_neg.remove_nodes_from(list(nx.isolates(g_neg)))
        if g_neg.number_of_edges() > 0:
            partition_neg = _run_louvain(g_neg)
        if partition_neg:
            rows_b_neg, summary_b_neg = analyze_louvain_partition(
                partition_neg, active_sents, g_neg, label="負面子圖"
            )
            louvain_rows_b += [{"立委": legislator, **row} for row in rows_b_neg]
            louvain_summary.update(summary_b_neg)

        # Step 6：節點明細
        node_rows = []
        for node in graph.nodes():
            sent  = active_sents.get(node, "UNKNOWN")
            cid_a = partition_a.get(node)   if partition_a   else None
            cid_b = None
            if sent == "POSITIVE" and partition_pos:
                cid_b = partition_pos.get(node)
            elif sent == "NEGATIVE" and partition_neg:
                cid_b = partition_neg.get(node)
            node_rows.append({
                "立委":         legislator,
                "用戶":         node,
                "情感標籤":     sent,
                "全圖分群ID":   cid_a,
                "陣營內分群ID": cid_b,
                "節點度數":     graph.degree(node, weight="weight"),
            })

        total_weight = sum(d.get("weight", 1) for _, _, d in graph.edges(data=True))
        logger.info(f"[{legislator}] Q={q_overall:.6f} Q+={q_pos:.6f} Q-={q_neg:.6f}")

        return {
            "legislator":                  legislator,
            "modularity":                  q_overall,
            "modularity_positive":         q_pos,
            "modularity_negative":         q_neg,
            "modularity_no_filter":        q_overall,
            "num_nodes":                   graph.number_of_nodes(),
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
            "reply_graph":                 graph,
            "reply_graph_no_filter":       graph,
            "communities":                 {},
            "communities_no_filter":       {},
            "spam_stats": {
                "total_comments":            len(records),
                "valid_comments":            len(records),
                "total_replies":             0,
                "valid_replies":             0,
                "total_users":               graph.number_of_nodes(),
                "valid_users":               graph.number_of_nodes(),
                "filtered_users":            0,
                "filtered_similar_comments": 0,
            },
        }

    # ── 批次分析 ──────────────────────────────────────────────────────────────

    def analyze_all_legislators(
        self,
        targets: Optional[List[str]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """批次分析多位立委，各自獨立建圖。回傳 {立委名: result_dict}"""
        data_dir = self.backup_dir / "legislator"
        if not data_dir.exists():
            logger.error(f"原始資料目錄不存在：{data_dir}")
            return {}

        legislators = targets if targets else [f.stem for f in sorted(data_dir.glob("*.json"))]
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
# Excel 輸出（四個工作表）
# ══════════════════════════════════════════════════════════════════════════════

def save_to_excel(results: Dict[str, Dict[str, Any]], output_path: str) -> None:
    """
    四個工作表：
      Sheet 1：立委Q值摘要          — 每位立委一行，含 Q 值與 Louvain 摘要統計
      Sheet 2：Louvain全圖分群明細  — 模式 A，每群一行（含成員列表）
      Sheet 3：陣營內部分群明細     — 模式 B，正/負子圖各自 Louvain 每群一行
      Sheet 4：節點明細             — 每個用戶一行，含情感標籤、兩種分群 ID、度數
    """
    if not PANDAS_AVAILABLE:
        raise RuntimeError("需要安裝 pandas：pip install pandas")
    try:
        import openpyxl  # noqa
    except ImportError:
        raise RuntimeError("需要安裝 openpyxl：pip install openpyxl")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    # ── Sheet 1：立委摘要 ────────────────────────────────────────────────────
    summary_rows = []
    for leg, r in results.items():
        bs = r.get("build_stats",       {})
        ed = r.get("edge_distribution", {})
        ls = r.get("louvain_summary",   {})
        summary_rows.append({
            "立委":              leg,
            "整體對立度Q":        round(r.get("modularity",          0), 6),
            "支持者內部分化Q":     round(r.get("modularity_positive", 0), 6),
            "反對者內部分化Q":     round(r.get("modularity_negative", 0), 6),
            "全圖Louvain_Q":      ls.get("全圖無標籤_Louvain_Q"),
            "全圖自動分群數":       ls.get("全圖無標籤_群組總數"),
            "全圖支持同溫層群數":   ls.get("全圖無標籤_支持同溫層群組數"),
            "全圖反對同溫層群數":   ls.get("全圖無標籤_反對同溫層群組數"),
            "全圖混戰區群數":       ls.get("全圖無標籤_混戰區群組數"),
            "正面子圖Louvain_Q":   ls.get("正面子圖_Louvain_Q"),
            "正面子圖分群數":       ls.get("正面子圖_群組總數"),
            "負面子圖Louvain_Q":   ls.get("負面子圖_Louvain_Q"),
            "負面子圖分群數":       ls.get("負面子圖_群組總數"),
            "參與用戶數":          r.get("num_nodes",      0),
            "互動對數":            r.get("num_edges",      0),
            "總互動次數m":         r.get("total_weight_m", 0),
            "網路緊密度":          round(r.get("matrix_density", 0), 6),
            "支持者人數":          bs.get("nodes_positive",       0),
            "反對者人數":          bs.get("nodes_negative",       0),
            "支持者內部互動":       ed.get("positive_internal",    0),
            "反對者內部互動":       ed.get("negative_internal",    0),
            "跨立場交鋒互動":       ed.get("cross_community",      0),
            "原始抓取筆數":         bs.get("total_records",        0),
            "丟棄_無情感標籤":      bs.get("skipped_no_sentiment", 0),
            "丟棄_自環":           bs.get("skipped_self_loop",    0),
            "移除孤立點數":         bs.get("isolates_removed",     0),
        })

    df1 = (
        pd.DataFrame(summary_rows)
        .sort_values("整體對立度Q", ascending=False)
        .reset_index(drop=True)
    )

    # ── Sheet 2：全圖 Louvain 明細（模式 A）─────────────────────────────────
    rows_a = []
    for r in results.values():
        rows_a.extend(r.get("_louvain_rows_a", []))
    df2 = pd.DataFrame(rows_a) if rows_a else pd.DataFrame()

    # ── Sheet 3：陣營內部 Louvain 明細（模式 B）──────────────────────────────
    rows_b = []
    for r in results.values():
        rows_b.extend(r.get("_louvain_rows_b", []))
    df3 = pd.DataFrame(rows_b) if rows_b else pd.DataFrame()

    # ── Sheet 4：節點明細 ────────────────────────────────────────────────────
    node_rows = []
    for r in results.values():
        node_rows.extend(r.get("_node_rows", []))
    df4 = pd.DataFrame(node_rows) if node_rows else pd.DataFrame()

    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        df1.to_excel(writer, sheet_name="立委Q值摘要",         index=False)
        if not df2.empty:
            df2.to_excel(writer, sheet_name="Louvain全圖分群明細", index=False)
        if not df3.empty:
            df3.to_excel(writer, sheet_name="陣營內部分群明細",    index=False)
        if not df4.empty:
            df4.to_excel(writer, sheet_name="節點明細",            index=False)

    logger.info(f"Excel 已輸出：{out}")
    print(f"\n[OK] Excel 已儲存至：{out}")


# ══════════════════════════════════════════════════════════════════════════════
# README.md 自動生成
# ══════════════════════════════════════════════════════════════════════════════

def generate_readme(results: Dict[str, Dict[str, Any]], md_path: str) -> None:
    """
    自動生成 README_PTT_Modularity.md，每次執行後覆蓋更新。
    包含：分析概述、名詞定義、建圖邏輯、Q 值公式、Louvain 算法說明、
          Excel 欄位定義（四個工作表）、本次執行結果摘要。
    """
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

    # 結果摘要表格
    summary_rows = []
    for leg, r in sorted(results.items(), key=lambda x: x[1].get("modularity", 0), reverse=True):
        ls  = r.get("louvain_summary", {})
        q   = r.get("modularity", 0)
        n_c = ls.get("全圖無標籤_群組總數",       "N/A")
        n_s = ls.get("全圖無標籤_支持同溫層群組數", "N/A")
        n_o = ls.get("全圖無標籤_反對同溫層群組數", "N/A")
        n_b = ls.get("全圖無標籤_混戰區群組數",    "N/A")
        summary_rows.append(
            f"| {leg} | {q:+.4f} | {r.get('num_nodes',0)} "
            f"| {n_c} | {n_s} | {n_o} | {n_b} |"
        )
    summary_table = "\n".join(summary_rows)

    md = f"""# PTT Modularity 分析結果說明

> **執行時間**：{run_time}
> **分析立委**：{n_legs} 位（{leg_names}）
> **原始留言筆數**：{total_records:,}
> **有效節點（用戶）數**：{total_users:,}
> **有效邊（互動對）數**：{total_edges:,}

---

## 目錄

1. [分析概述](#分析概述)
2. [名詞定義](#名詞定義)
3. [建圖邏輯](#建圖邏輯)
4. [Q 值公式與解讀](#q-值公式與解讀)
5. [Louvain 算法說明](#louvain-算法說明)
6. [Excel 欄位定義](#excel-欄位定義)
7. [本次執行結果摘要](#本次執行結果摘要)

---

## 分析概述

本模組針對 PTT 政治版（gossiping）上與各立委相關的討論串，建立**用戶回覆網路圖**
並計算 Modularity Q 值，衡量討論社群的「正反對立程度」與「內部分化程度」。
同時使用 Louvain 算法進行無監督分群，從資料本身找出互動社群，再與情感標籤交叉分析。

### 資料來源

| 類型 | 路徑 | 說明 |
|------|------|------|
| 原始爬蟲 | `backend/backups/data/ptt/legislator/{{立委}}.json` | PTT 留言 flat 格式，每筆含 post_author、comment_author 等欄位 |
| Gemini 情感標籤 | `backend/labeled/ptt/{{立委}}.json` | 每篇：`post_author`＋頂層「情感標籤」為發文者；「留言情感」內為各留言者之標籤。亦相容舊版扁平 `使用者` 列 |

---

## 名詞定義

| 名詞 | 定義 |
|------|------|
| **post_author（發文者）** | 在 PTT 上發起討論串的用戶 |
| **comment_author（留言者）** | 在討論串底下回覆的用戶 |
| **sudo node（虛擬立委節點）** | 概念上代表立委的虛擬錨點，只用於識別資料歸屬，完全不進入建圖與 Q 計算 |
| **POSITIVE（支持者）** | Gemini 判斷：該用戶對此立委持支持/正面立場 |
| **NEGATIVE（反對者）** | Gemini 判斷：該用戶對此立委持反對/負面立場（含支持罷免）|
| **情感聚合（多數決）** | 同一用戶在同一立委下有多筆標籤時，取多數決；平局保守給 NEGATIVE |
| **嚴格策略** | 建邊時要求邊的兩端用戶都必須有 P/N 標籤，否則整條邊捨棄 |
| **孤立點（isolates）** | 無任何邊連接的節點，建圖後移除，不影響 Q 計算 |
| **同溫層效應** | Q 值偏高，代表正反雙方各自與同立場者互動，減少跨立場交流 |
| **支持同溫層群組** | Louvain 分出的群組中，支持者佔比 ≥ 70% |
| **反對同溫層群組** | Louvain 分出的群組中，反對者佔比 ≥ 70%（即支持者佔比 ≤ 30%）|
| **混戰區群組** | 支持者佔比介於 30%–70% 之間，正反用戶頻繁交火 |
| **群內互動強度** | 群組內所有邊的權重總和，代表該群用戶之間的互動頻率 |

---

## 建圖邏輯

```
【Step 1：有向圖】

  comment_author ──→ post_author
  （留言者在某討論串下回覆了發文者 → 一次有方向的互動）

  ✅ 納入條件（嚴格策略，三個條件同時滿足）：
    1. comment_author 在 Gemini 標籤中有 POSITIVE 或 NEGATIVE
    2. post_author    在 Gemini 標籤中有 POSITIVE 或 NEGATIVE
    3. 兩者不得為同一人（排除自環）

  ❌ 丟棄情況：
    - 任一端無情感標籤（NEUTRAL、未標注、純幽靈用戶均丟棄）
    - 發文者即留言者（自環）
    - 帳號欄位為空

  邊權重：兩人之間的回覆次數（有向圖中累加計次）

【Step 2：無向圖轉換】

  w_undirected(u, v) = w(u→v) + w(v→u)
  雙向回覆合併，權重累加 → 最終為無向加權圖

【Step 3：清理】

  移除孤立點（圖中 degree = 0 的節點）
  確保每個進入分析的節點都至少有一條邊
```

---

## Q 值公式與解讀

### 整體對立 Q（標籤劃分法）

$$Q = \\frac{{1}}{{2m}} \\sum_{{ij}} \\Bigl[ A_{{ij}} - \\frac{{k_i \\, k_j}}{{2m}} \\Bigr] \\cdot \\delta(c_i,\\, c_j)$$

| 符號 | 說明 |
|------|------|
| $A_{{ij}}$ | 用戶 i 與 j 之間的邊權重（互動次數）|
| $k_i$ | 用戶 i 的加權度數（總互動次數）|
| $m$ | 圖中所有邊的權重總和 |
| $\\delta(c_i, c_j)$ | 同一社群為 1，不同社群為 0 |
| 社群劃分 | $\\{{$POSITIVE 用戶$\\}}$，$\\{{$NEGATIVE 用戶$\\}}$，$\\{{$其他$\\}}$ |

**核心概念**：Q > 0 代表「實際的同立場互動」超過「隨機網路的預期值」，即存在同溫層效應。

| Q 值範圍 | 意義 |
|----------|------|
| Q > 0.4 | 強烈同溫層效應，正反各自為陣 |
| 0.2 ≤ Q < 0.4 | 中度分化，有陣營感但仍有跨立場互動 |
| 0 ≤ Q < 0.2 | 低度分化，正反混雜互動 |
| Q < 0 | 跨立場交鋒為主（混戰狀態）|

### 正/負面內部分化 Q（Louvain）

針對純支持者子圖 / 純反對者子圖，各自跑 Louvain 後計算 Q。
衡量「同一陣營內部是否存在更細的小圈圈結構」。

| Q 值範圍 | 意義 |
|----------|------|
| Q > 0.6 | 陣營內部高度碎片化（各自為政，凝聚力弱）|
| 0.3 ≤ Q ≤ 0.6 | 陣營內有明確的核心子群 |
| Q < 0.3 | 陣營內部緊密，彼此互動頻繁（鐵板一塊）|

---

## Louvain 算法說明

### 算法原理

Louvain 是一種**貪婪優化**的社群偵測算法，目標是最大化圖的 Modularity Q 值。
**不需要事先指定群數**，由算法自動決定最佳分群數量與邊界。

**執行步驟**：

```
1. 初始化：每個節點各自為一個獨立社群
2. 對每個節點，嘗試移入「各鄰居所在的社群」
   → 選擇使整體 Q 增量最大的移法
3. 重複步驟 2 直到 Q 值無法再提升（達到局部最優）
4. 將每個社群壓縮為「超節點」，以超節點之間的邊重建圖
5. 對新圖重複步驟 1–3（多層次優化）
```

本模組使用 `python-louvain` 套件，`random_state=42` 確保結果可重現。

### 兩種 Louvain 使用方式

#### 模式 A：無標籤全圖自動分群（Sheet 2）

```
目的：讓算法自己找出「互動最緊密的圈子」，完全不依賴預設標籤

流程：完整回覆圖 → Louvain 分群 → 對各群計算 Gemini 標籤比例 → 群組定性

解讀重點：
  - 群組純度高（≥70%）→ 用戶的互動行為自然反映立場分化（同溫層）
  - 混戰區群組多 → 正反用戶互動密集，立場邊界模糊
  - 分群數量多（如 50+ 群）→ 討論破碎，無法形成大陣營
```

#### 模式 B：先分正負陣營再各自分群（Sheet 3）

```
目的：了解「同一陣營內部的派系結構」

流程：
  POSITIVE 用戶子圖 → Louvain → 找出支持者內部的小圈圈
  NEGATIVE 用戶子圖 → Louvain → 找出反對者內部的小圈圈

解讀重點：
  - 支持者只分出 1 群 → 支持者是鐵板一塊，行動一致
  - 支持者分出 10 群 → 支持者各有不同的討論圈，凝聚力弱
  - 陣營內分群數 >> 另一陣營 → 兩陣營組織化程度差異大
```

### 群組屬性判定規則

```
支持者佔比 = 支持者人數 / (支持者人數 + 反對者人數)
（計算時排除無情感標籤的用戶）

≥ 70%         → 支持同溫層（純支持圈）
50% ~ 70%     → 混戰區（偏支持，但反對聲音明顯）
30% ~ 50%     → 混戰區（偏反對，但支持聲音存在）
≤ 30%         → 反對同溫層（純反對圈）
```

---

## Excel 欄位定義

### Sheet 1：立委Q值摘要

| 欄位 | 說明 | 範圍 |
|------|------|------|
| 立委 | 立委姓名 | — |
| 整體對立度Q | 標籤劃分法 Q，衡量正反陣營分離程度 | −1 ~ 1 |
| 支持者內部分化Q | 純支持者子圖 Louvain Q，衡量支持者內部分裂程度 | 0 ~ 1 |
| 反對者內部分化Q | 純反對者子圖 Louvain Q，衡量反對者內部分裂程度 | 0 ~ 1 |
| 全圖Louvain_Q | 無標籤全圖 Louvain 的 Q 值 | 0 ~ 1 |
| 全圖自動分群數 | 模式 A 分出的群組總數 | 正整數 |
| 全圖支持同溫層群數 | 模式 A 中支持佔比 ≥70% 的群組數 | 正整數 |
| 全圖反對同溫層群數 | 模式 A 中反對佔比 ≥70% 的群組數（支持 ≤30%）| 正整數 |
| 全圖混戰區群數 | 模式 A 中支持佔比 30%–70% 的群組數 | 正整數 |
| 正面子圖Louvain_Q | 模式 B 支持者子圖的 Louvain Q | 0 ~ 1 |
| 正面子圖分群數 | 模式 B 支持者陣營內分出幾個小群 | 正整數 |
| 負面子圖Louvain_Q | 模式 B 反對者子圖的 Louvain Q | 0 ~ 1 |
| 負面子圖分群數 | 模式 B 反對者陣營內分出幾個小群 | 正整數 |
| 參與用戶數 | 最終進入分析的節點數（已過濾無標籤用戶與孤立點）| 正整數 |
| 互動對數 | 無向圖的邊數（有多少對用戶之間存在互動）| 正整數 |
| 總互動次數m | 所有邊的權重總和（實際留言互動次數）| 正整數 |
| 網路緊密度 | 實際邊數 / 最大可能邊數，越高代表用戶彼此越密集互動 | 0 ~ 1 |
| 支持者人數 | 有 POSITIVE 標籤且在圖中的用戶數 | 正整數 |
| 反對者人數 | 有 NEGATIVE 標籤且在圖中的用戶數 | 正整數 |
| 支持者內部互動 | 兩端都是 POSITIVE 的邊的權重總和 | 正整數 |
| 反對者內部互動 | 兩端都是 NEGATIVE 的邊的權重總和 | 正整數 |
| 跨立場交鋒互動 | 一端 POSITIVE 一端 NEGATIVE 的邊的權重總和 | 正整數 |
| 原始抓取筆數 | 爬蟲 JSON 中的原始留言筆數（含所有過濾前）| 正整數 |
| 丟棄_無情感標籤 | 因嚴格策略（任一端缺標籤）丟棄的筆數 | 正整數 |
| 丟棄_自環 | 發文者與留言者相同而丟棄的筆數 | 正整數 |
| 移除孤立點數 | 建圖後無邊連接而移除的節點數 | 正整數 |

### Sheet 2：Louvain全圖分群明細（模式 A）

| 欄位 | 說明 |
|------|------|
| 立委 | 立委姓名 |
| 分析範圍 | 固定為「全圖無標籤」|
| 群組ID | Louvain 分配的群組編號（0 起始，按人數降序排列）|
| 群組人數 | 該群組的節點總數 |
| 支持者人數 | 群組內 POSITIVE 標籤用戶數 |
| 反對者人數 | 群組內 NEGATIVE 標籤用戶數 |
| 無標籤人數 | 群組內無有效標籤的用戶數（本模組嚴格策略下應為 0）|
| 支持者佔比 | 支持者 / (支持者 + 反對者)，不含無標籤 |
| 群組屬性 | 支持同溫層 / 反對同溫層 / 混戰區（見門檻規則）|
| 群內互動強度 | 群組內所有邊的權重總和（衡量群組凝聚力）|
| 成員列表 | 群組內所有用戶帳號，逗號分隔 |

### Sheet 3：陣營內部分群明細（模式 B）

欄位定義同 Sheet 2。
「分析範圍」欄位值為「正面子圖」（支持者陣營）或「負面子圖」（反對者陣營）。
注意：兩個子圖的群組 ID 各自獨立編號（都從 0 開始），不可跨子圖比較 ID。

### Sheet 4：節點明細

| 欄位 | 說明 |
|------|------|
| 立委 | 立委姓名 |
| 用戶 | PTT 帳號（已正規化為小寫）|
| 情感標籤 | POSITIVE / NEGATIVE（Gemini 多數決聚合後的最終標籤）|
| 全圖分群ID | 模式 A（無標籤全圖 Louvain）中該用戶所屬的群組 ID |
| 陣營內分群ID | 模式 B 中該用戶在本陣營子圖的群組 ID（跨陣營不可比）|
| 節點度數 | 該用戶的加權度數（所有互動次數之和，代表活躍程度）|

---

## 本次執行結果摘要

| 立委 | 整體對立Q | 參與用戶數 | 自動群組數 | 支持同溫層群 | 反對同溫層群 | 混戰區群 |
|------|:---------:|:----------:|:----------:|:-----------:|:-----------:|:-------:|
{summary_table}

**解讀提示**：
- 整體對立 Q 越高 → 正反用戶越傾向只與同立場者互動
- 自動群組數越多 → 討論越破碎，越難形成大陣營
- 混戰區群組多 → 正反用戶互動密集，對立程度高但不是純同溫層
- 支持/反對同溫層群組差異大 → 兩陣營組織化程度不對等

---

*本文件由 `ptt_modularity_full.py` 自動生成，每次執行後自動覆蓋更新。*
*群組定性門檻：支持同溫層 ≥70%、反對同溫層 ≤30%、其餘為混戰區。*
*情感聚合：多數決，平局給 NEGATIVE。建圖策略：嚴格（兩端都需有標籤）。*
"""

    out.write_text(md, encoding="utf-8")
    logger.info(f"README 已輸出：{out}")
    print(f"[OK] README 已儲存至：{out}")


# ══════════════════════════════════════════════════════════════════════════════
# CLI 入口
# ══════════════════════════════════════════════════════════════════════════════

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="PTT Modularity 分析（各立委獨立建圖，嚴格情感策略，含 Louvain 分群）"
    )
    p.add_argument("--targets",       nargs="+", default=None,   help="指定立委名單（預設全部）")
    p.add_argument("--backup-dir",    default=None,               help="原始爬蟲資料目錄")
    p.add_argument("--sentiment-dir", default=None,               help="Gemini 標籤目錄")
    p.add_argument("--output",        default=DEFAULT_OUTPUT,     help="Excel 輸出路徑")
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

    analyzer = PTTModularityAnalyzer(
        backup_dir    = _resolve(args.backup_dir),
        sentiment_dir = _resolve(getattr(args, "sentiment_dir", None)),
    )

    print("\n" + "=" * 60)
    print("PTT Modularity 分析（各立委獨立建圖 + Louvain 分群）")
    print("=" * 60)

    results = analyzer.analyze_all_legislators(args.targets)
    if not results:
        print("\n[ERROR] 無任何有效分析結果")
        return

    # 終端摘要
    print(f"\n成功分析 {len(results)} 位立委：")
    print(f"{'立委':<10} {'對立度Q':>10} {'全圖群數':>8} {'用戶數':>6} {'邊數':>6}")
    print("-" * 48)
    for leg, r in sorted(results.items(), key=lambda x: x[1].get("modularity", 0), reverse=True):
        n_c = r.get("louvain_summary", {}).get("全圖無標籤_群組總數", "-")
        print(
            f"{leg:<10} "
            f"{r.get('modularity', 0):>+10.6f} "
            f"{str(n_c):>8} "
            f"{r.get('num_nodes', 0):>6} "
            f"{r.get('num_edges', 0):>6}"
        )

    # 輸出 Excel
    if PANDAS_AVAILABLE:
        save_to_excel(results, args.output)
    else:
        print("\n[INFO] 請安裝 pandas、openpyxl 以輸出 Excel")

    # 輸出 README.md（與 Excel 同資料夾，固定名稱）
    md_path = _md_path_from_excel(args.output)
    generate_readme(results, md_path)


if __name__ == "__main__":
    import sys
    backend_dir = _project_root / "backend"
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    main()