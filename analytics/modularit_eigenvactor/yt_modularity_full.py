#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube Modularity 計算模組（各立委獨立建圖，嚴格情感策略）
含 Louvain 無標籤自動分群 + 群組成分分析 + 自動生成 README.md

================================================================================
📋 整體邏輯流程
================================================================================

【資料來源】（雙檔，與 PTT 類似：標註與結構分離）
  - 建圖／回覆結構：backend/backups/data/youtube/legislator/{立委}.json
      每支影片含「留言資料」陣列，每筆有主留言 + 回覆（可多層巢狀）
  - 用戶情感標籤：backend/backups/labeled/yt/{立委}.json
      欄位：使用者（含@）、情感標籤（POSITIVE/NEGATIVE/NEUTRAL）
  - 頻道政治傾向（補齊用）：data/yt_channel_kmt_dpp_map.json（親藍／親綠／中立關鍵字）
      對每支影片的「頻道名稱」做最長關鍵字匹配，將該則主留言／回覆計入使用者對
      POSITIVE/NEGATIVE 頻道之「票數」；僅標註檔無 P／N 或需覆蓋時以頻道票數多數決
      補齊（標註檔仍優先覆蓋同帳號）。

【YT vs PTT 差異對照】

  PTT：
    comment_author → post_author（同一篇文下所有留言回覆發文者）

  YT — 策略 A（本模組預設，推薦）：
    - 不納入頻道主；每一則「主留言」視同小發文；回覆者 ──→ 被回覆者（遞歸巢狀）。
    - **影片層級錨點（預設）**：每支影片一節點，該片曾出現之 P/N 帳號與影片節點連邊，模擬 PTT 同文錨點之橫向連結；錨點不參與 Newman 標籤 Q。
    - Newman（整體對立度）僅在「去掉影片節點後之使用者子圖」上、依標籤計算（僅用戶間回覆邊）；Louvain 於含錨點之完整圖上執行。虛擬立委（sudo）仍不進 Q／Louvain 圖。

【虛擬立委節點（sudo 錨點）】
  - 不加入 networkx 的 Q／Louvain 計算圖。
  - 策略 A：若某則主留言完全無回覆，該則無法形成用戶邊；在 Q 與分群**計算完成後**，
    將該主留言者記錄為對 "__sudo__{立委}" 的連線（筆數＝無回覆主留言串數），僅供 Excel「sudo互動明細」
    與資料歸屬，類比 PTT 中對立委錨點的歸檔，**不影響**已算出的 Q 值。

【建圖邏輯】
  Step 1：有向圖（僅回覆鏈）
    規則一（有回覆）：
      回覆層遞歸：每個回覆者 ──→ 其直接被回覆的對象（主留言者或上一層回覆者）
    規則二（無回覆的主留言）：
      不建用戶邊；於後處理記錄 → sudo 錨點（見上）
    嚴格策略：兩端都有 P/N 標籤才建邊

  Step 2：無向化
    w(u,v) = w(u→v) + w(v→u)

  Step 3：移除孤立點

【Louvain 分群】
  模式 A：無標籤全圖分群
  模式 B：正/負子圖各自分群

【輸出】
  - Excel：至多五個工作表（無策略 A sudo 連線時不輸出空之 sudo 明細表）
  - README.md：與 Excel 同資料夾，固定命名 README_YT_Modularity.md

================================================================================
🔧 使用方式
================================================================================

  cd backend
  python -m analytics.modularit_eigenvactor.yt_modularity_full
  python -m analytics.modularit_eigenvactor.yt_modularity_full --targets 丁學忠 牛煦庭
  python -m analytics.modularit_eigenvactor.yt_modularity_full --labeled-dir backups/labeled/yt --backup-dir backups/data/youtube
  python -m analytics.modularit_eigenvactor.yt_modularity_full --output outputs/modularity/yt_results.xlsx
  python -m analytics.modularit_eigenvactor.yt_modularity_full --channel-fallback   # 啟用頻道關鍵字補齊（預設關閉）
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
YT_BACKUP_DIR         = _project_root / "backend" / "backups" / "data" / "youtube"
YT_LABELED_BACKUP_DIR = _project_root / "backend" / "backups" / "labeled" / "yt"
YT_CHANNEL_MAP_JSON   = _current_file.parent / "data" / "yt_channel_kmt_dpp_map.json"
DEFAULT_OUTPUT        = "D:/GitHub/social-media-analize/backend/analytics/outputs/modularity/yt_modularity_results.xlsx"

logger = logging.getLogger(__name__)

# ── 常數 ──────────────────────────────────────────────────────────────────────
VALID_SENTIMENTS  = {"POSITIVE", "NEGATIVE"}
MIN_NODES_FOR_Q   = 3
THRESHOLD_SUPPORT = 0.70
THRESHOLD_OPPOSE  = 0.30

# sudo node 前綴（避免與實際用戶 ID 碰撞）
SUDO_NODE_PREFIX = "__sudo__"
# 影片層級錨點（與 sudo 相同：不參與 Newman 標籤 Q，僅用於橫向連結／Louvain）
VIDEO_NODE_PREFIX = "__video__"

# 含虛擬立委錨點建圖：互動邊（回覆）與屬性邊（連向立委錨點）權重
WEIGHT_YT_REPLY       = 2.0
WEIGHT_YT_PSEUDO_LEG  = 1.0
WEIGHT_YT_VIDEO       = 1.0


# ══════════════════════════════════════════════════════════════════════════════
# 工具函式
# ══════════════════════════════════════════════════════════════════════════════

def _normalize_yt_user(name: str) -> str:
    """
    YT 用戶名正規化：只去除前後空格，保留 @ 符號。
    labeled JSON 和 data JSON 都帶 @，直接 strip 即可。
    """
    if not name or not isinstance(name, str):
        return ""
    return name.strip()


def _sudo_node_id(legislator: str) -> str:
    """產生 sudo node 的唯一 ID。"""
    return f"{SUDO_NODE_PREFIX}{legislator}"


def _is_video_node(n: str) -> bool:
    return isinstance(n, str) and n.startswith(VIDEO_NODE_PREFIX)


def _video_node_id(video: Dict[str, Any], index: int) -> str:
    """自影片 JSON 取得穩定影片錨點 ID（優先自 watch?v= 擷取）。"""
    url = (video.get("影片網址") or "").strip()
    m = re.search(r"[?&]v=([A-Za-z0-9_-]{6,})", url)
    if m:
        return f"{VIDEO_NODE_PREFIX}{m.group(1)}"
    if url:
        h = abs(hash(url)) % (10**12)
        return f"{VIDEO_NODE_PREFIX}h{h}"
    return f"{VIDEO_NODE_PREFIX}idx{index}"


def _collect_pn_users_single_video(
    video: Dict[str, Any],
    sents: Dict[str, str],
) -> set:
    """單支影片留言樹中曾出現、且具 P/N 標籤之帳號（normalize 後）。"""
    out: set = set()

    def _walk_replies(replies: List[Dict[str, Any]]) -> None:
        for reply in replies or []:
            if not isinstance(reply, dict):
                continue
            ru = _normalize_yt_user((reply.get("回覆留言用戶") or "").strip())
            if ru and sents.get(ru) in VALID_SENTIMENTS:
                out.add(ru)
            _walk_replies(reply.get("回覆") or [])

    for item in video.get("留言資料") or []:
        if not isinstance(item, dict):
            continue
        main = item.get("主留言") or {}
        mu = _normalize_yt_user((main.get("用戶名") or "").strip())
        if mu and sents.get(mu) in VALID_SENTIMENTS:
            out.add(mu)
        _walk_replies(item.get("回覆") or [])
    return out


def _yt_digraph_from_replies(
    videos: List[Dict[str, Any]],
    sents: Dict[str, str],
) -> Tuple[nx.DiGraph, Counter, Dict[str, int]]:
    """
    僅回覆鏈有向圖 + sudo_bridge（無回覆主留言、主文有 P/N 者計入）。
    回傳 (digraph, sudo_bridge, counters)。
    """
    digraph = nx.DiGraph()
    skipped_no_sentiment = 0
    skipped_self_loop = 0
    total_main_comments = 0
    main_no_reply_threads = 0
    reply_edges = 0
    sudo_bridge = Counter()

    def _add_edge(src: str, tgt: str) -> None:
        nonlocal skipped_no_sentiment, skipped_self_loop, reply_edges
        if src == tgt:
            skipped_self_loop += 1
            return
        if src not in sents or tgt not in sents:
            skipped_no_sentiment += 1
            return
        if digraph.has_edge(src, tgt):
            digraph[src][tgt]["weight"] += 1
        else:
            digraph.add_edge(src, tgt, weight=1)
        reply_edges += 1

    def _process_replies(
        replies: List[Dict[str, Any]],
        parent_user: str,
    ) -> None:
        for reply in replies:
            if not isinstance(reply, dict):
                continue
            replier_raw = (reply.get("回覆留言用戶") or "").strip()
            replier = _normalize_yt_user(replier_raw)
            if replier:
                _add_edge(replier, parent_user)
                next_parent = replier if replier else parent_user
            else:
                next_parent = parent_user
            nested = reply.get("回覆", [])
            if nested:
                _process_replies(nested, next_parent)

    for video in videos:
        for comment_item in video.get("留言資料", []):
            main = comment_item.get("主留言", {})
            if not main:
                continue
            total_main_comments += 1
            main_user_raw = (main.get("用戶名") or "").strip()
            main_user = _normalize_yt_user(main_user_raw)
            if not main_user:
                continue
            replies = comment_item.get("回覆", [])
            if replies:
                _process_replies(replies, main_user)
            else:
                main_no_reply_threads += 1
                if main_user in sents and sents.get(main_user) in VALID_SENTIMENTS:
                    sudo_bridge[main_user] += 1

    ctr = {
        "total_main_comments": total_main_comments,
        "main_no_reply_threads": main_no_reply_threads,
        "skipped_self_loop": skipped_self_loop,
        "skipped_no_sentiment": skipped_no_sentiment,
        "reply_edges": reply_edges,
    }
    return digraph, sudo_bridge, ctr


def _undirect_weighted_digraph(digraph: nx.DiGraph) -> nx.Graph:
    graph = nx.Graph()
    for u, v, d in digraph.edges(data=True):
        w = d.get("weight", 1)
        if graph.has_edge(u, v):
            graph[u][v]["weight"] += w
        else:
            graph.add_edge(u, v, weight=w)
    graph.add_nodes_from(digraph.nodes())
    return graph


def _user_subgraph_for_newman(graph: nx.Graph) -> nx.Graph:
    """去掉影片錨點後之使用者子圖，並移除孤立點（供 Newman 標籤 Q）。"""
    users = [n for n in graph.nodes() if not _is_video_node(n)]
    sg = graph.subgraph(users).copy()
    sg.remove_nodes_from(list(nx.isolates(sg)))
    return sg


def _load_yt_channel_match_entries(map_path: Path) -> List[Tuple[int, str, str]]:
    """
    載入頻道關鍵字，回傳 [(字元長, tier, keyword), ...] 已依長度遞減排序，供最長匹配。
    tier 為 POSITIVE / NEGATIVE / NEUTRAL。
    """
    if not map_path.exists():
        logger.warning(f"找不到頻道對照表：{map_path}，頻道補齊停用")
        return []
    try:
        data = json.loads(map_path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.error(f"讀取頻道對照表失敗：{e}")
        return []
    entries: List[Tuple[int, str, str]] = []
    for tier in ("POSITIVE", "NEGATIVE", "NEUTRAL"):
        for kw in data.get(tier) or []:
            if isinstance(kw, str) and kw.strip():
                s = kw.strip()
                entries.append((len(s), tier, s))
    entries.sort(key=lambda x: -x[0])
    return entries


def _classify_channel_tier(
    channel_name: str,
    entries: List[Tuple[int, str, str]],
) -> Optional[str]:
    s = (channel_name or "").strip()
    if not s or not entries:
        return None
    for _, tier, kw in entries:
        if kw in s:
            return tier
    return None


def _walk_reply_tree_collect_users(replies: Any, acc: List[str]) -> None:
    if not isinstance(replies, list):
        return
    for r in replies:
        if not isinstance(r, dict):
            continue
        u = _normalize_yt_user(r.get("回覆留言用戶"))
        if u:
            acc.append(u)
        _walk_reply_tree_collect_users(r.get("回覆"), acc)


def _collect_all_users_from_videos(videos: List[Dict[str, Any]]) -> set:
    """備份 JSON 內曾發言（主留言或任何巢狀回覆）的不重複帳號。"""
    seen: set = set()
    for video in videos:
        if not isinstance(video, dict):
            continue
        for item in video.get("留言資料") or []:
            if not isinstance(item, dict):
                continue
            main = item.get("主留言") or {}
            mu = _normalize_yt_user(main.get("用戶名"))
            if mu:
                seen.add(mu)
            buf: List[str] = []
            _walk_reply_tree_collect_users(item.get("回覆"), buf)
            for u in buf:
                seen.add(u)
    return seen


def _count_raw_unique_yt_users(videos: List[Dict[str, Any]]) -> int:
    """備份 JSON 內所有主留言／巢狀回覆的不重複帳號數（含 @）。"""
    return len(_collect_all_users_from_videos(videos))


def _polarization_index_from_user_edges(
    graph: nx.Graph,
    node_sentiments: Dict[str, str],
    pseudo_node_id: str,
) -> Tuple[Optional[float], Dict[str, float]]:
    """
    情感極化指數（僅計入「用戶—用戶」邊，不含連向虛擬立委的邊）：
      PI = 1 - (跨立場邊權重和 / 雙端皆有 P/N 之用戶邊權重和)
    跨立場：一端 POSITIVE、一端 NEGATIVE。
    """
    cross_w = 0.0
    total_w = 0.0
    for u, v, data in graph.edges(data=True):
        if u == pseudo_node_id or v == pseudo_node_id:
            continue
        w = float(data.get("weight", 1))
        su = node_sentiments.get(u)
        sv = node_sentiments.get(v)
        if su not in VALID_SENTIMENTS or sv not in VALID_SENTIMENTS:
            continue
        total_w += w
        if su != sv:
            cross_w += w
    if total_w <= 0:
        return None, {
            "cross_stance_weight": cross_w,
            "labeled_user_edge_weight": total_w,
            "cross_stance_ratio": None,
        }
    ratio = cross_w / total_w
    return 1.0 - ratio, {
        "cross_stance_weight": cross_w,
        "labeled_user_edge_weight": total_w,
        "cross_stance_ratio": ratio,
    }


def _build_graph_pseudo_legislator(
    videos:          List[Dict[str, Any]],
    node_sentiments: Dict[str, str],
    legislator:      str,
    w_reply:         float = WEIGHT_YT_REPLY,
    w_leg:           float = WEIGHT_YT_PSEUDO_LEG,
) -> Tuple[nx.Graph, Dict[str, Any]]:
    """
    含虛擬立委錨點：回覆者→被回覆者（嚴格雙端 P/N）之互動邊權重 w_reply；
    凡在備份曾出現且具 P/N 之帳號，皆與錨點連屬性邊權重 w_leg（避免僅單句主留言者被孤立刪除）。
    """
    sents = dict(node_sentiments)
    pseudo = _sudo_node_id(legislator)

    digraph = nx.DiGraph()
    skipped_no_sentiment = 0
    skipped_self_loop    = 0
    reply_edge_events    = 0

    def _add_edge(src: str, tgt: str) -> None:
        nonlocal skipped_no_sentiment, skipped_self_loop, reply_edge_events
        if src == tgt:
            skipped_self_loop += 1
            return
        if src not in sents or tgt not in sents:
            skipped_no_sentiment += 1
            return
        if sents.get(src) not in VALID_SENTIMENTS or sents.get(tgt) not in VALID_SENTIMENTS:
            skipped_no_sentiment += 1
            return
        if digraph.has_edge(src, tgt):
            digraph[src][tgt]["weight"] += 1
        else:
            digraph.add_edge(src, tgt, weight=1)
        reply_edge_events += 1

    def _process_replies(
        replies:     List[Dict[str, Any]],
        parent_user: str,
    ) -> None:
        for reply in replies or []:
            if not isinstance(reply, dict):
                continue
            replier = _normalize_yt_user((reply.get("回覆留言用戶") or "").strip())
            if replier:
                _add_edge(replier, parent_user)
                next_parent = replier
            else:
                next_parent = parent_user
            nested = reply.get("回覆", [])
            if nested:
                _process_replies(nested, next_parent)

    for video in videos:
        for comment_item in video.get("留言資料") or []:
            main = comment_item.get("主留言") or {}
            if not main:
                continue
            main_user = _normalize_yt_user((main.get("用戶名") or "").strip())
            if not main_user:
                continue
            replies = comment_item.get("回覆", [])
            if replies:
                _process_replies(replies, main_user)

    graph = nx.Graph()
    for u, v, d in digraph.edges(data=True):
        cnt = float(d.get("weight", 1))
        w = cnt * w_reply
        if graph.has_edge(u, v):
            graph[u][v]["weight"] += w
        else:
            graph.add_edge(u, v, weight=w)

    appearing = _collect_all_users_from_videos(videos)
    pn_in_backup = {u for u in appearing if sents.get(u) in VALID_SENTIMENTS}
    for u in pn_in_backup:
        if graph.has_edge(u, pseudo):
            graph[u][pseudo]["weight"] += w_leg
        else:
            graph.add_edge(u, pseudo, weight=w_leg)

    graph.add_nodes_from(pn_in_backup)
    if pseudo not in graph:
        graph.add_node(pseudo)

    pi_val, pi_detail = _polarization_index_from_user_edges(graph, sents, pseudo)
    n_anch = sum(1 for u, v in graph.edges() if pseudo in (u, v))
    stats: Dict[str, Any] = {
        "pseudo_leg_node_id":           pseudo,
        "pseudo_graph_users_pn":        len(pn_in_backup),
        "pseudo_graph_edges_user_user": graph.number_of_edges() - n_anch,
        "pseudo_graph_edges_to_anchor": n_anch,
        "pseudo_reply_edge_events":     reply_edge_events,
        "pseudo_skipped_no_sentiment":  skipped_no_sentiment,
        "pseudo_skipped_self_loop":     skipped_self_loop,
        "polarization_index":           pi_val,
        "polarization_detail":          pi_detail,
        "weight_reply":                 w_reply,
        "weight_pseudo_leg":            w_leg,
    }
    return graph, stats


def _channel_vote_from_videos(
    videos: List[Dict[str, Any]],
    entries: List[Tuple[int, str, str]],
) -> Dict[str, Counter]:
    """每位使用者在 POSITIVE/NEGATIVE 頻道下留言／回覆次數（同一則影片同一頻道重複計）。"""
    user_vote: Dict[str, Counter] = defaultdict(Counter)
    for video in videos:
        if not isinstance(video, dict):
            continue
        ch = video.get("頻道名稱") or ""
        tier = _classify_channel_tier(ch, entries)
        if tier not in VALID_SENTIMENTS:
            continue
        for item in video.get("留言資料") or []:
            if not isinstance(item, dict):
                continue
            main = item.get("主留言") or {}
            mu = _normalize_yt_user(main.get("用戶名"))
            if mu:
                user_vote[mu][tier] += 1
            buf: List[str] = []
            _walk_reply_tree_collect_users(item.get("回覆"), buf)
            for u in buf:
                user_vote[u][tier] += 1
    return user_vote


def _fallback_pn_from_channel_votes(user_vote: Dict[str, Counter]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for u, ctr in user_vote.items():
        pos = int(ctr.get("POSITIVE", 0))
        neg = int(ctr.get("NEGATIVE", 0))
        if pos == 0 and neg == 0:
            continue
        if pos > neg:
            out[u] = "POSITIVE"
        elif neg > pos:
            out[u] = "NEGATIVE"
        else:
            out[u] = "NEGATIVE"
    return out


def _aggregate_sentiment(labels: List[str]) -> str:
    """
    多筆標籤 → 多數決聚合。
    只計算 POSITIVE / NEGATIVE，忽略 NEUTRAL。
    平局給 NEGATIVE（保守估計）。
    """
    counts = Counter(s for s in labels if s in VALID_SENTIMENTS)
    if not counts:
        return "UNKNOWN"
    top = counts.most_common()
    if len(top) >= 2 and top[0][1] == top[1][1]:
        return "NEGATIVE"
    return top[0][0]


def _classify_cluster(pos: int, neg: int) -> str:
    """四段式群組定性（對稱）。"""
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
    return str(Path(excel_path).parent / "README_YT_Modularity.md")


# ══════════════════════════════════════════════════════════════════════════════
# Louvain 結果分析
# ══════════════════════════════════════════════════════════════════════════════

def analyze_louvain_partition(
    partition:       Dict[str, int],
    node_sentiments: Dict[str, str],
    graph:           nx.Graph,
    label:           str = "全圖",
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """分析 Louvain 分群結果，排除 sudo node 計算成分比例。"""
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
        # 排除 sudo、影片錨點，僅用戶計入「群組人數」與正負統計
        user_nodes = [
            n for n in nodes
            if not n.startswith(SUDO_NODE_PREFIX) and not _is_video_node(n)
        ]
        sudo_count = sum(1 for n in nodes if n.startswith(SUDO_NODE_PREFIX))
        video_anchor_count = sum(1 for n in nodes if _is_video_node(n))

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
            "sudo節點數":   sudo_count,
            "影片錨點節點數": video_anchor_count,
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
# 標籤劃分 Modularity（PTT / FB / YT 共用）
# ══════════════════════════════════════════════════════════════════════════════

class YouTubeModularityAnalyzerFull:
    """
    供 ptt_modularity_full / fb_modularity_full / yt_modularity_full 呼叫。
    - sentiment_filter=None：三社群（POSITIVE / NEGATIVE / 其他）標籤劃分 Q
    - sentiment_filter=POSITIVE|NEGATIVE：該陣營子圖上 Louvain 分群的 Modularity Q
    """

    @staticmethod
    def _edge_distribution_weighted(
        graph: nx.Graph,
        node_sentiments: Dict[str, str],
    ) -> Dict[str, float]:
        positive_internal = 0.0
        negative_internal = 0.0
        cross_community = 0.0
        neutral_involved = 0.0
        for u, v, data in graph.edges(data=True):
            w = float(data.get("weight", 1))
            su, sv = node_sentiments.get(u), node_sentiments.get(v)
            if su == "POSITIVE" and sv == "POSITIVE":
                positive_internal += w
            elif su == "NEGATIVE" and sv == "NEGATIVE":
                negative_internal += w
            elif su in VALID_SENTIMENTS and sv in VALID_SENTIMENTS and su != sv:
                cross_community += w
            else:
                neutral_involved += w
        return {
            "positive_internal": positive_internal,
            "negative_internal": negative_internal,
            "cross_community": cross_community,
            "neutral_involved": neutral_involved,
        }

    @staticmethod
    def _matrix_density(graph: nx.Graph) -> float:
        n = graph.number_of_nodes()
        if n < 2:
            return 0.0
        max_e = n * (n - 1) / 2
        return graph.number_of_edges() / max_e if max_e > 0 else 0.0

    @staticmethod
    def _labeled_ratio(graph: nx.Graph, node_sentiments: Dict[str, str]) -> float:
        nodes = list(graph.nodes())
        if not nodes:
            return 0.0
        labeled = sum(1 for n in nodes if node_sentiments.get(n) in VALID_SENTIMENTS)
        return labeled / len(nodes)

    @staticmethod
    def _compute_modularity_by_sentiment(
        graph: nx.Graph,
        node_sentiments: Dict[str, str],
        sentiment_filter: Optional[str] = None,
    ) -> Tuple[float, float, float, Dict[str, Any], Dict[str, float]]:
        edge_dist = YouTubeModularityAnalyzerFull._edge_distribution_weighted(
            graph, node_sentiments
        )
        lcr = YouTubeModularityAnalyzerFull._labeled_ratio(graph, node_sentiments)

        if graph.number_of_nodes() == 0:
            return 0.0, 0.0, 0.0, {}, edge_dist

        if sentiment_filter is None:
            nodes = list(graph.nodes())
            pos_set = {n for n in nodes if node_sentiments.get(n) == "POSITIVE"}
            neg_set = {n for n in nodes if node_sentiments.get(n) == "NEGATIVE"}
            other_set = set(nodes) - pos_set - neg_set
            communities = [s for s in (pos_set, neg_set, other_set) if s]
            try:
                q = nx.community.modularity(graph, communities, weight="weight")
            except Exception:
                q = 0.0
            density = YouTubeModularityAnalyzerFull._matrix_density(graph)
            comm_out: Dict[str, Any] = {}
            if pos_set:
                comm_out["POSITIVE"] = sorted(pos_set)
            if neg_set:
                comm_out["NEGATIVE"] = sorted(neg_set)
            if other_set:
                comm_out["OTHER"] = sorted(other_set)
            return float(q), float(density), float(lcr), comm_out, edge_dist

        if sentiment_filter not in ("POSITIVE", "NEGATIVE"):
            return 0.0, 0.0, float(lcr), {}, edge_dist

        subset = {
            n for n in graph.nodes()
            if node_sentiments.get(n) == sentiment_filter
        }
        if len(subset) < 2:
            return 0.0, 0.0, float(lcr), {}, edge_dist

        sg = graph.subgraph(subset).copy()
        if sg.number_of_edges() == 0:
            return 0.0, 0.0, float(lcr), {}, edge_dist

        density = YouTubeModularityAnalyzerFull._matrix_density(sg)
        q_val = 0.0
        if LOUVAIN_AVAILABLE:
            try:
                part = community_louvain.best_partition(sg, weight="weight", random_state=42)
                clusters: Dict[int, List[str]] = defaultdict(list)
                for n, cid in part.items():
                    clusters[cid].append(n)
                sets = [set(v) for v in clusters.values() if v]
                if len(sets) >= 1:
                    q_val = nx.community.modularity(sg, sets, weight="weight")
            except Exception as e:
                logger.warning(f"子圖 Louvain Modularity 失敗：{e}")
                q_val = 0.0
        return (
            float(q_val),
            float(density),
            float(lcr),
            {sentiment_filter: sorted(subset)},
            edge_dist,
        )


# ══════════════════════════════════════════════════════════════════════════════
# 核心類別
# ══════════════════════════════════════════════════════════════════════════════

class YTModularityAnalyzer:
    """
    YouTube Modularity 計算器。

    各立委獨立建圖流程：
      1. 讀取用戶情感標籤（backups/labeled/yt/{立委}.json）
      2. 讀取留言與回覆結構（backups/data/youtube/legislator/{立委}.json）
      3. 嚴格策略建圖（串內回覆邊；預設加影片錨點；不建 sudo）
      4. Newman 整體／正負子圖 Q（僅使用者子圖，不含影片錨點）
      5. Louvain 模式 A（全圖，預設含影片錨點）
      6. Louvain 模式 B（正/負子圖）
    """

    def __init__(
        self,
        backup_dir:  Optional[Path] = None,
        labeled_dir: Optional[Path] = None,
        use_channel_fallback: bool = False,
        channel_map_path: Optional[Path] = None,
        use_video_anchors: bool = True,
    ) -> None:
        self.backup_dir  = Path(backup_dir)  if backup_dir  else YT_BACKUP_DIR
        self.labeled_dir = Path(labeled_dir) if labeled_dir else YT_LABELED_BACKUP_DIR
        self.use_channel_fallback = use_channel_fallback
        self.channel_map_path = Path(channel_map_path) if channel_map_path else YT_CHANNEL_MAP_JSON
        self.use_video_anchors = use_video_anchors
        self._channel_match_entries: List[Tuple[int, str, str]] = []
        if self.use_channel_fallback:
            self._channel_match_entries = _load_yt_channel_match_entries(self.channel_map_path)

    # ── 情感標籤載入 ──────────────────────────────────────────────────────────

    def _load_gemini_sentiments(self, legislator: str) -> Dict[str, str]:
        """
        讀取 backups/labeled/yt/{立委}.json 的用戶情感標籤。
        格式：{"使用者": "@xxx", "情感標籤": "POSITIVE"/"NEGATIVE"/"NEUTRAL", ...}
        """
        f = self.labeled_dir / f"{legislator}.json"
        if not f.exists():
            logger.warning(f"[{legislator}] 找不到標註檔：{f}")
            return {}

        raw_labels: Dict[str, List[str]] = defaultdict(list)
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                data = [data] if data else []
            for r in data:
                if not isinstance(r, dict):
                    continue
                # 支援「使用者」和「用戶」兩種欄位名
                user  = _normalize_yt_user(r.get("使用者") or r.get("用戶") or "")
                label = (r.get("情感標籤") or "").strip().upper()
                if user and label:
                    raw_labels[user].append(label)
        except Exception as e:
            logger.error(f"[{legislator}] 讀取標註檔失敗：{e}")
            return {}

        result: Dict[str, str] = {}
        for user, labels in raw_labels.items():
            agg = _aggregate_sentiment(labels)
            if agg != "UNKNOWN":
                result[user] = agg

        n_pos = sum(1 for s in result.values() if s == "POSITIVE")
        n_neg = sum(1 for s in result.values() if s == "NEGATIVE")
        logger.info(f"[{legislator}] 標註情感：{len(result)} 位（P={n_pos} N={n_neg}）")
        return result

    def _merge_labeled_and_channel_fallback(
        self,
        legislator: str,
        videos: List[Dict[str, Any]],
        labeled: Dict[str, str],
    ) -> Tuple[Dict[str, str], Dict[str, Any]]:
        """
        標註檔 P/N 優先；其餘帳號依「頻道名稱」對親藍／親綠關鍵字做最長匹配，
        在同使用者於 POSITIVE/NEGATIVE 頻道下之留言＋回覆次數上多數決（平手 NEGATIVE）。
        """
        raw_n = _count_raw_unique_yt_users(videos)
        st: Dict[str, Any] = {
            "yt_raw_unique_commenters":      raw_n,
            "yt_labeled_pn_users":          len(labeled),
            "yt_channel_fallback_enabled":  self.use_channel_fallback and bool(self._channel_match_entries),
            "yt_channel_fallback_pn_users": 0,
            "yt_merged_pn_users":           0,
            "yt_pn_from_channel_only":      0,
        }
        if not self.use_channel_fallback or not self._channel_match_entries:
            merged = dict(labeled)
            st["yt_merged_pn_users"] = len(merged)
            return merged, st

        uv = _channel_vote_from_videos(videos, self._channel_match_entries)
        fb = _fallback_pn_from_channel_votes(uv)
        merged = dict(fb)
        merged.update(labeled)
        labeled_set = set(labeled.keys())
        st["yt_channel_fallback_pn_users"] = len(fb)
        st["yt_merged_pn_users"] = len(merged)
        st["yt_pn_from_channel_only"] = sum(1 for u in merged if u not in labeled_set)
        logger.info(
            f"[{legislator}] 情感合併：標註檔P/N={len(labeled)} 僅頻道推算={st['yt_pn_from_channel_only']} "
            f"合併後P/N帳號={len(merged)} 備份不重複留言帳號={raw_n}"
        )
        return merged, st

    # ── 原始資料載入 ──────────────────────────────────────────────────────────

    def _load_raw_videos(self, legislator: str) -> List[Dict[str, Any]]:
        """讀取 backups/data/youtube/legislator/{立委}.json，回傳影片列表。"""
        data_dir = self.backup_dir / "legislator"
        f = data_dir / f"{legislator}.json"
        if not f.exists():
            logger.warning(f"[{legislator}] 找不到原始資料：{f}")
            return []
        try:
            data   = json.loads(f.read_text(encoding="utf-8"))
            videos = data if isinstance(data, list) else ([data] if data else [])
            total_comments = sum(len(v.get("留言資料", [])) for v in videos)
            logger.info(f"[{legislator}] 影片：{len(videos)} 支，主留言：{total_comments} 筆")
            return videos
        except Exception as e:
            logger.error(f"[{legislator}] 讀取原始資料失敗：{e}")
            return []

    # ── 建圖（YT 嚴格策略）──────────────────────────────────────────────────

    def _build_graph_strict(
        self,
        videos:          List[Dict[str, Any]],
        node_sentiments: Dict[str, str],
        legislator:      str,
        use_video_anchors: bool = True,
    ) -> Tuple[nx.Graph, Dict[str, str], Dict[str, Any], Counter]:
        """
        策略 A：主留言＝小發文；「回覆鏈」建邊。頻道主不進圖。

          規則一（有回覆）：回覆者 ──→ 被回覆者（遞歸所有層）
          規則二（無回覆的主留言）：不建用戶邊；另計入 sudo_bridge（於 Q 計算後輸出明細）

        嚴格策略：兩端都有 P/N 標籤才建回覆邊。

        use_video_anchors=True（預設）：每支影片一個錨點節點，凡該片出現之 P/N 帳號皆與錨點連邊
        （權重 WEIGHT_YT_VIDEO），使同片留言者橫向相連；錨點不參與 Newman 標籤 Q。
        """
        sents = dict(node_sentiments)

        digraph, sudo_bridge, ctr = _yt_digraph_from_replies(videos, sents)
        total_main_comments = ctr["total_main_comments"]
        main_no_reply_threads = ctr["main_no_reply_threads"]
        skipped_self_loop = ctr["skipped_self_loop"]
        skipped_no_sentiment = ctr["skipped_no_sentiment"]
        reply_edges = ctr["reply_edges"]

        graph = _undirect_weighted_digraph(digraph)

        if use_video_anchors:
            for idx, video in enumerate(videos):
                if not isinstance(video, dict):
                    continue
                vid = _video_node_id(video, idx)
                users = _collect_pn_users_single_video(video, sents)
                if not users:
                    continue
                for u in users:
                    if u not in graph:
                        graph.add_node(u)
                    if graph.has_edge(u, vid):
                        graph[u][vid]["weight"] += WEIGHT_YT_VIDEO
                    else:
                        graph.add_edge(u, vid, weight=WEIGHT_YT_VIDEO)

        isolates = list(nx.isolates(graph))
        graph.remove_nodes_from(isolates)

        active_nodes = set(graph.nodes())
        active_sents = {u: s for u, s in sents.items() if u in active_nodes}

        user_nodes = [
            n for n in active_nodes
            if not n.startswith(SUDO_NODE_PREFIX) and not _is_video_node(n)
        ]

        sb_threads = int(sum(sudo_bridge.values()))
        sb_users = len(sudo_bridge)
        n_video_nodes = sum(1 for n in graph.nodes() if _is_video_node(n)) if use_video_anchors else 0
        n_uv_e = (
            sum(1 for u, v in graph.edges() if _is_video_node(u) or _is_video_node(v))
            if use_video_anchors else 0
        )
        stats = {
            "legislator":             legislator,
            "sudo_node_id":           _sudo_node_id(legislator),
            "sudo_in_graph":          False,
            "use_video_anchors":      use_video_anchors,
            "video_anchor_nodes":     n_video_nodes,
            "user_video_anchor_edges": n_uv_e,
            "total_main_comments":    total_main_comments,
            "main_no_reply_threads":  main_no_reply_threads,
            "skipped_self_loop":      skipped_self_loop,
            "skipped_no_sentiment":   skipped_no_sentiment,
            "sudo_edges":             0,
            "reply_edges":            reply_edges,
            "sudo_bridge_threads":    sb_threads,
            "sudo_bridge_users":      sb_users,
            "nodes_total":            len(user_nodes),
            "nodes_with_sudo":        graph.number_of_nodes(),
            "edges_total":            graph.number_of_edges(),
            "nodes_positive":         sum(1 for n in user_nodes if active_sents.get(n) == "POSITIVE"),
            "nodes_negative":         sum(1 for n in user_nodes if active_sents.get(n) == "NEGATIVE"),
            "isolates_removed":       len(isolates),
        }
        _va = f"，影片錨點={n_video_nodes}，用戶↔影片邊={n_uv_e}" if use_video_anchors else ""
        logger.info(
            f"[{legislator}] 建圖：{stats['nodes_with_sudo']} 節點（無sudo），"
            f"{stats['edges_total']} 邊，回覆邊={reply_edges}，"
            f"無回覆主留言串={main_no_reply_threads}，"
            f"策略A sudo 待連線={sb_threads} 串／{sb_users} 人，"
            f"P={stats['nodes_positive']} N={stats['nodes_negative']}{_va}"
        )
        return graph, active_sents, stats, sudo_bridge

    # ── 單一立委分析 ──────────────────────────────────────────────────────────

    def analyze_legislator(self, legislator: str) -> Optional[Dict[str, Any]]:
        """對單一立委執行完整分析流程。"""
        logger.info(f"\n{'='*60}\n[{legislator}] 開始分析\n{'='*60}")

        labeled = self._load_gemini_sentiments(legislator)
        videos = self._load_raw_videos(legislator)
        if not videos:
            logger.warning(f"[{legislator}] 無原始資料，跳過")
            return None

        node_sentiments, yt_merge_stats = self._merge_labeled_and_channel_fallback(
            legislator, videos, labeled
        )
        if not node_sentiments:
            logger.warning(f"[{legislator}] 無有效 P/N 標註可建圖，跳過")
            return None

        graph, active_sents, build_stats, sudo_bridge = self._build_graph_strict(
            videos, node_sentiments, legislator, use_video_anchors=self.use_video_anchors
        )
        build_stats.update(yt_merge_stats)

        _g_pseudo, pseudo_leg_stats = _build_graph_pseudo_legislator(
            videos, node_sentiments, legislator
        )
        raw_uc = float(build_stats.get("yt_raw_unique_commenters") or 0)
        if raw_uc > 0:
            pseudo_leg_stats["coverage_core_interaction_ratio"] = build_stats["nodes_total"] / raw_uc
            pseudo_leg_stats["coverage_pn_appearing_in_backup_ratio"] = (
                pseudo_leg_stats.get("pseudo_graph_users_pn", 0) / raw_uc
            )
        else:
            pseudo_leg_stats["coverage_core_interaction_ratio"] = None
            pseudo_leg_stats["coverage_pn_appearing_in_backup_ratio"] = None

        graph_newman = _user_subgraph_for_newman(graph)
        active_sents_nm = {u: s for u, s in active_sents.items() if u in graph_newman}

        if (
            len(graph_newman) < MIN_NODES_FOR_Q
            or graph_newman.number_of_edges() == 0
            or build_stats["nodes_total"] < MIN_NODES_FOR_Q
        ):
            logger.warning(f"[{legislator}] 圖太小，跳過")
            return None

        q_overall, density, lcr, _, edge_dist = (
            YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
                graph_newman, active_sents_nm, sentiment_filter=None
            )
        )
        q_pos, _, _, _, _ = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
            graph_newman, active_sents_nm, sentiment_filter="POSITIVE"
        )
        q_neg, _, _, _, _ = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
            graph_newman, active_sents_nm, sentiment_filter="NEGATIVE"
        )

        louvain_rows_a  = []
        louvain_summary = {}
        partition_a = _run_louvain(graph)
        if partition_a is not None:
            rows_a, summary_a = analyze_louvain_partition(
                partition_a, active_sents, graph, label="全圖無標籤"
            )
            louvain_rows_a  = [{"立委": legislator, **row} for row in rows_a]
            louvain_summary.update(summary_a)

        louvain_rows_b = []
        partition_pos  = None
        partition_neg  = None

        pos_nodes = {
            n for n, s in active_sents.items()
            if s == "POSITIVE" and not n.startswith(SUDO_NODE_PREFIX)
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
            if s == "NEGATIVE" and not n.startswith(SUDO_NODE_PREFIX)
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

        node_rows = []
        for node in graph.nodes():
            if _is_video_node(node):
                sent = "（影片錨點）"
                node_type = "影片錨點"
            else:
                sent = active_sents.get(node, "UNKNOWN")
                node_type = "用戶"
            cid_a = partition_a.get(node) if partition_a else None
            cid_b = None
            if sent == "POSITIVE" and partition_pos:
                cid_b = partition_pos.get(node)
            elif sent == "NEGATIVE" and partition_neg:
                cid_b = partition_neg.get(node)
            node_rows.append({
                "立委":         legislator,
                "用戶":         node,
                "節點類型":     node_type,
                "是否sudo節點": False,
                "情感標籤":     sent,
                "全圖分群ID":   cid_a,
                "陣營內分群ID": cid_b,
                "節點度數":     graph.degree(node, weight="weight"),
            })

        sudo_interaction_rows: List[Dict[str, Any]] = []
        sudo_id = _sudo_node_id(legislator)
        for uid, cnt in sorted(sudo_bridge.items(), key=lambda x: (-x[1], x[0])):
            if cnt <= 0:
                continue
            sudo_interaction_rows.append({
                "立委":           legislator,
                "sudo錨點":       sudo_id,
                "用戶":           uid,
                "連向sudo次數":    int(cnt),
                "情感標籤":       node_sentiments.get(uid, "UNKNOWN"),
                "備註":           "策略A：無回覆主留言，於Q/Louvain後歸於立委錨點（不進Q圖）",
            })
        if sudo_interaction_rows:
            logger.info(
                f"[{legislator}] 策略A sudo 明細：{build_stats.get('sudo_bridge_threads', 0)} 串，"
                f"{len(sudo_interaction_rows)} 位使用者"
            )

        total_weight = sum(d.get("weight", 1) for _, _, d in graph.edges(data=True))
        total_weight_newman = sum(
            d.get("weight", 1) for _, _, d in graph_newman.edges(data=True)
        )
        _pi = pseudo_leg_stats.get("polarization_index")
        _pi_s = f"{_pi:.6f}" if _pi is not None else "N/A"
        logger.info(
            f"[{legislator}] Q={q_overall:.6f} Q+={q_pos:.6f} Q-={q_neg:.6f} | "
            f"含錨點極化PI={_pi_s}"
        )

        return {
            "legislator":                  legislator,
            "modularity":                  q_overall,
            "modularity_positive":         q_pos,
            "modularity_negative":         q_neg,
            "modularity_no_filter":        q_overall,
            "num_nodes":                   build_stats["nodes_total"],
            "num_nodes_with_sudo":         build_stats["nodes_with_sudo"],
            "num_edges":                   graph.number_of_edges(),
            "num_edges_newman_subgraph":   graph_newman.number_of_edges(),
            "total_weight_m":              total_weight,
            "total_weight_m_newman_subgraph": total_weight_newman,
            "matrix_density":              density,
            "matrix_density_no_filter":    density,
            "edge_distribution":           edge_dist,
            "edge_distribution_no_filter": edge_dist,
            "louvain_summary":             louvain_summary,
            "node_sentiments":             active_sents,
            "node_sentiments_no_filter":   active_sents,
            "build_stats":                 build_stats,
            "pseudo_legislator_stats":     pseudo_leg_stats,
            "_louvain_rows_a":             louvain_rows_a,
            "_louvain_rows_b":             louvain_rows_b,
            "_node_rows":                  node_rows,
            "_sudo_interaction_rows":      sudo_interaction_rows,
            "reply_graph":                 graph,
            "newman_user_subgraph":        graph_newman,
            "reply_graph_no_filter":       graph,
            "communities":                 {},
            "communities_no_filter":       {},
            "spam_stats": {
                "total_comments":            build_stats["total_main_comments"],
                "valid_comments":            build_stats["total_main_comments"],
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
        """批次分析多位立委。回傳 {立委名: result_dict}"""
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
# Excel 輸出（五個工作表）
# ══════════════════════════════════════════════════════════════════════════════

def _yt_excel_metric_guide_rows() -> List[Dict[str, str]]:
    """「指標說明」工作表列資料（長文解讀）。"""
    return [
        {
            "分類": "Newman 整體對立度（使用者子圖）",
            "對應欄位": "【僅回覆網】Newman整體Q 等",
            "說明與解讀": (
                "可比性與 PTT「標籤劃分 Newman Q」一致：僅在「用戶—用戶」邊上計算，**不含**影片錨點節點與用戶↔影片邊。"
                "邊僅來自「回覆者→被回覆者」累積之無向邊，兩端皆須有 P/N；並移除使用者子圖上之孤立點。"
                "若預設啟用「影片錨點建圖」，全圖仍含錨點以利 Louvain，但 Newman Q 專用上述子圖，避免錨點扭曲標籤模組度。"
                "越接近 1 表示支持／反對／其他在邊結構上越分離；接近 0 或負值表示跨立場互動相對多。"
            ),
        },
        {
            "分類": "影片層級錨點（預設）與 Louvain",
            "對應欄位": "影片錨點節點數、全圖Louvain_Q、Louvain全圖分群明細",
            "說明與解讀": (
                "每支影片一節點（ID 前綴類似 __video__），凡該片曾出現之 P/N 帳號與該節點連邊，模擬 PTT「同文錨點」之橫向連結，"
                "緩解僅回覆網時大量星狀小樹導致 Louvain 群數過多、Q 值虛高之現象。"
                "Louvain 於**含錨點之完整無向圖**上執行；錨點不參與 Newman Q。"
                "若需舊版「僅回覆邊、無錨點」建圖，請使用 --reply-only-graph。"
            ),
        },
        {
            "分類": "含虛擬立委錨點建圖",
            "對應欄位": "【含錨點建圖】極化指數PI、跨立場邊權重占比",
            "說明與解讀": (
                "另建一張圖：互動邊權重=回覆次數×2（可調）；凡備份中曾出現且具 P/N 之帳號，皆與虛擬錨點連一條權重 1 的屬性邊，"
                "使僅單句留言者仍留在圖中，不會因孤立被刪。因全員共鄰 Newman Q 在此類星型結構下不具鑑別度，"
                "改算「情感極化指數」PI = 1 −（用戶間跨立場邊權重和 ÷ 雙端皆有 P/N 之用戶邊權重和），"
                "其中跨立場指一端 POSITIVE、一端 NEGATIVE；連向錨點的邊不計入分子分母。PI 越高表示同溫層（同立場）互動權重相對越高。"
            ),
        },
        {
            "分類": "社群覆蓋率",
            "對應欄位": "覆蓋率_核心互動、覆蓋率_PN曾於備份出現",
            "說明與解讀": (
                "覆蓋率_核心互動 = 【僅回覆網】參與節點數 ÷ 備份不重複留言帳號；反映有多少比例的人曾進入「有回覆互動」子圖。"
                "覆蓋率_PN曾於備份出現 = 含錨點圖中納入之 P/N 人數（曾於備份出現）÷ 備份總帳號；"
                "若遠小於 1，表示多數帳號僅路過或未標成 P/N。兩者並列可對老闆說明：人數變少是因演算法需要社交邊，非資料遺失。"
            ),
        },
        {
            "分類": "頻道補齊",
            "對應欄位": "頻道關鍵字推算等",
            "說明與解讀": "預設關閉。若啟用 --channel-fallback，會依頻道名稱關鍵字補齊無標註帳號之 P/N，與本表「僅標註檔」欄位並存時請留意定義差異。",
        },
    ]


def save_to_excel(results: Dict[str, Dict[str, Any]], output_path: str) -> None:
    """
    工作表：
      Sheet 0：指標說明（各欄位與雙模式定義）
      Sheet 1：立委Q值摘要
      Sheet 2：Louvain全圖分群明細（模式 A）
      Sheet 3：陣營內部分群明細（模式 B）
      Sheet 4：節點明細
      Sheet 5：sudo互動明細（策略A：無回覆主留言→錨點；無資料不寫入）
    """
    if not PANDAS_AVAILABLE:
        raise RuntimeError("需要安裝 pandas：pip install pandas")
    try:
        import openpyxl  # noqa
    except ImportError:
        raise RuntimeError("需要安裝 openpyxl：pip install openpyxl")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    # ── Sheet 1 ──────────────────────────────────────────────────────────────
    summary_rows = []
    for leg, r in results.items():
        bs = r.get("build_stats",       {})
        ed = r.get("edge_distribution", {})
        ls = r.get("louvain_summary",   {})
        pl = r.get("pseudo_legislator_stats") or {}
        pdet = pl.get("polarization_detail") or {}
        pi = pl.get("polarization_index")
        summary_rows.append({
            "立委":              leg,
            "備份不重複留言帳號":  bs.get("yt_raw_unique_commenters"),
            "標註檔P_N人數":      bs.get("yt_labeled_pn_users"),
            "頻道關鍵字推算P_N":   bs.get("yt_channel_fallback_pn_users"),
            "合併後P_N帳號數":    bs.get("yt_merged_pn_users"),
            "僅頻道補齊人數":      bs.get("yt_pn_from_channel_only"),
            "策略A_sudo連線串數": bs.get("sudo_bridge_threads"),
            "策略A_sudo連線人數": bs.get("sudo_bridge_users"),
            "啟用影片錨點建圖": bs.get("use_video_anchors"),
            "影片錨點節點數": bs.get("video_anchor_nodes"),
            "用戶↔影片錨點邊數": bs.get("user_video_anchor_edges"),
             "整體對立度Q":        round(r.get("modularity",          0), 6),
            "【含錨點建圖】極化指數PI": round(pi, 6) if pi is not None else None,
            "【含錨點】跨立場邊權重占比": round(pdet.get("cross_stance_ratio", 0), 6)
            if pdet.get("cross_stance_ratio") is not None else None,
            "【含錨點】圖內P_N人數(連錨點)": pl.get("pseudo_graph_users_pn"),
            "覆蓋率_核心互動":      pl.get("coverage_core_interaction_ratio"),
            "覆蓋率_PN曾於備份出現": pl.get("coverage_pn_appearing_in_backup_ratio"),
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
            "→sudo次數":           bs.get("sudo_edges",           0),
            "無回覆主留言串數":     bs.get("main_no_reply_threads", 0),
            "回覆間互動次數":       bs.get("reply_edges",          0),
            "支持者內部互動":       ed.get("positive_internal",    0),
            "反對者內部互動":       ed.get("negative_internal",    0),
            "跨立場交鋒互動":       ed.get("cross_community",      0),
            "原始主留言筆數":       bs.get("total_main_comments",  0),
            "丟棄_無情感標籤":      bs.get("skipped_no_sentiment", 0),
            "丟棄_自環":           bs.get("skipped_self_loop",    0),
            "移除孤立點數":         bs.get("isolates_removed",     0),
        })

    df1 = (
        pd.DataFrame(summary_rows)
        .sort_values("【僅回覆網】Newman整體Q", ascending=False)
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

    sudo_rows = []
    for r in results.values():
        sudo_rows.extend(r.get("_sudo_interaction_rows", []))
    df5 = (
        pd.DataFrame(sudo_rows).sort_values(["立委", "連向sudo次數"], ascending=[True, False])
        if sudo_rows else pd.DataFrame()
    )

    df_guide = pd.DataFrame(_yt_excel_metric_guide_rows())

    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        df_guide.to_excel(writer, sheet_name="指標說明", index=False)
        df1.to_excel(writer, sheet_name="立委Q值摘要",         index=False)
        if not df2.empty:
            df2.to_excel(writer, sheet_name="Louvain全圖分群明細", index=False)
        if not df3.empty:
            df3.to_excel(writer, sheet_name="陣營內部分群明細",    index=False)
        if not df4.empty:
            df4.to_excel(writer, sheet_name="節點明細",            index=False)
        if not df5.empty:
            df5.to_excel(writer, sheet_name="sudo互動明細",         index=False)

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
    total_main_nr = sum(r.get("build_stats", {}).get("main_no_reply_threads", 0) for r in results.values())

    summary_rows = []
    for leg, r in sorted(results.items(), key=lambda x: x[1].get("modularity", 0), reverse=True):
        ls  = r.get("louvain_summary", {})
        bs  = r.get("build_stats", {})
        q   = r.get("modularity", 0)
        n_c = ls.get("全圖無標籤_群組總數",       "N/A")
        n_s = ls.get("全圖無標籤_支持同溫層群組數", "N/A")
        n_o = ls.get("全圖無標籤_反對同溫層群組數", "N/A")
        n_b = ls.get("全圖無標籤_混戰區群組數",    "N/A")
        summary_rows.append(
            f"| {leg} | {q:+.4f} | {r.get('num_nodes',0)} "
            f"| {n_c} | {n_s} | {n_o} | {n_b} "
            f"| {bs.get('main_no_reply_threads',0)} | {bs.get('reply_edges',0)} |"
        )
    summary_table = "\n".join(summary_rows)

    md = f"""# YouTube Modularity 分析結果說明

> **執行時間**：{run_time}
> **分析立委**：{n_legs} 位（{leg_names}）
> **有效節點（用戶）數**：{total_users:,}
> **有效邊（互動對）數**：{total_edges:,}
> **無回覆主留言串（未建邊）合計**：{total_main_nr:,}

---

## 目錄

1. [分析概述](#分析概述)
2. [YT 與 PTT 版本差異](#yt-與-ptt-版本差異)
3. [名詞定義](#名詞定義)
4. [建圖邏輯](#建圖邏輯)
5. [Q 值公式與解讀](#q-值公式與解讀)
6. [Louvain 算法說明](#louvain-算法說明)
7. [Excel 欄位定義](#excel-欄位定義)
8. [本次執行結果摘要](#本次執行結果摘要)

---

## 分析概述

本模組針對立委相關 YouTube 影片的留言與回覆，建立**回覆網路＋（預設）影片層級錨點**並計算 Modularity Q 值。
**用戶情感**來自 `backups/labeled/yt/{{立委}}.json`；**留言與巢狀回覆結構**來自
`backups/data/youtube/legislator/{{立委}}.json`（兩檔併用）。
**虛擬立委（sudo）不進 Q／Louvain 圖**；**影片錨點**僅用於橫向連結，**Newman 標籤 Q 在去掉影片節點後之使用者子圖上計算**（與 PTT 可比）。Louvain 於含錨點之完整圖上執行，以緩解僅回覆網時星狀小樹導致之群數過多、Louvain Q 虛高。

---

## YT 與 PTT 版本差異

| 項目 | PTT 版 | YT 版（本模組）|
|------|--------|---------------|
| 立委節點 | 虛擬節點不進圖 | **同左：不進圖** |
| 建邊邏輯 | comment_author → post_author | 策略A：回覆者 → 被回覆者（遞歸）；無回覆主留言 **不建用戶邊**，Q 後記錄→sudo |
| 橫向錨點 | 同篇文之發文者錨點 | **（預設）每支影片一錨點節點**，該片出現之 P/N 帳號與錨點連邊；`--reply-only-graph` 可關閉 |
| 邊結構 | 兩層（留言者/發文者）| 多層巢狀（遞歸處理）|
| 用戶名格式 | PTT ID（小寫英數）| YT 帳號（含 @ 符號）|
| 用戶名 normalize | 小寫 + 去括號 | 只 strip 空格，保留 @ |
| 情感標籤檔 | labeled/ptt | `backups/labeled/yt/{{立委}}.json` |
| 建圖結構檔 | backups 爬蟲 | `backups/data/youtube/legislator/{{立委}}.json` |

---

## 名詞定義

| 名詞 | 定義 |
|------|------|
| **主留言者** | 在影片下直接留言的用戶（第一層）|
| **回覆者** | 回覆主留言或回覆其他回覆的用戶（第二層以下）|
| **無回覆主留言串** | 該主留言下完全無任何回覆的討論串筆數；**不進 Q 圖**，於 Q／Louvain **計算完成後** 在「sudo互動明細」歸於立委錨點（有 P/N 之主留言者）|
| **POSITIVE（支持者）** | 標註：對此立委持支持/正面立場 |
| **NEGATIVE（反對者）** | 標註：對此立委持反對/負面立場 |
| **嚴格策略** | 邊的兩端都有 P/N 標籤才建邊（僅用戶 ↔ 用戶）|
| **回覆間互動次數** | 有向建邊累加後對應之**用戶間**互動次數（無向化前之「回覆邊」計數）|

---

## 建圖邏輯

```
【Step 1：有向圖（遞歸處理）】

  規則一（有回覆時）：
    回覆者 A ──→ 被回覆者 B（A 的直接上一層）
    遞歸：若 A 的回覆底下還有回覆者 C，則 C ──→ A

  規則二（無回覆的主留言）：
    不建用戶邊；主留言者視為「小發文者」，於 Modularity／Louvain 跑完後
    另列與 __sudo__{{立委}} 之連線（僅明細，不進 Q 圖）

  嚴格策略（兩端都滿足）：
    1. 建邊兩端都有 POSITIVE 或 NEGATIVE 標籤
    2. 兩者不得相同（排除自環）

【Step 2：無向化】
  w(u,v) = w(u→v) + w(v→u)

【Step 2b：影片層級錨點（預設，可比 PTT 同文錨點）】
  每支影片一節點（ID 含 __video__ 前綴）；該片留言樹中曾出現且具 P/N 之帳號與該節點加無向邊（權重可調）。
  錨點不參與 Newman 標籤 Q；Louvain 使用含錨點之完整圖。

【Step 3：清理】
  移除孤立點

【Step 4：策略 A — Q 計算完成後】
  無回覆主留言且主留言者有 P/N 標籤者 → sudo互動明細（連向sudo次數＝該帳號之無回覆串數）
```

---

## Q 值公式與解讀

$$Q = \\frac{{1}}{{2m}} \\sum_{{ij}} \\Bigl[ A_{{ij}} - \\frac{{k_i k_j}}{{2m}} \\Bigr] \\cdot \\delta(c_i, c_j)$$

社群劃分：POSITIVE 用戶集 / NEGATIVE 用戶集 / 其他（**無虛擬立委、無影片錨點；僅使用者子圖上之 Newman Q**）

| Q 值 | 意義 |
|------|------|
| > 0.4 | 強烈同溫層效應 |
| 0.2–0.4 | 中度分化 |
| 0–0.2 | 低度分化 |
| < 0 | 混戰（跨立場互動為主）|

---

## Louvain 算法說明

### 模式 A：無標籤全圖分群
完整圖 → Louvain 分群 → 計算各群成分時 **Louvain 列仍保留「sudo節點數」欄位，恆為 0**

### 模式 B：先分正負陣營再各自分群
分別對純支持者、純反對者子圖跑 Louvain。

### 群組定性規則
```
支持者佔比 = 支持者人數 / (支持者 + 反對者)

≥ 70%   → 支持同溫層
30–70%  → 混戰區
≤ 30%   → 反對同溫層
```

---

## Excel 欄位定義

### Sheet 1：立委Q值摘要

| 欄位 | 說明 | 範圍 |
|------|------|------|
| 整體對立度Q | 標籤劃分全圖 Q | −1 ~ 1 |
| 支持者內部分化Q | 純支持者子圖 Louvain Q | 0 ~ 1 |
| 反對者內部分化Q | 純反對者子圖 Louvain Q | 0 ~ 1 |
| →sudo次數 | 相容欄位：回覆圖內 **恆為 0**；實際「策略A sudo」見下列兩欄 | 0 |
| 策略A_sudo連線串數／人數 | 無回覆主留言中、主留言者有 P/N 者之串數與涉及人數（不進 Q）| 非負整數 |
| 無回覆主留言串數 | 主留言下無任何回覆的串數（未建用戶邊）| 非負整數 |
| 回覆間互動次數 | 用戶間有向建邊之累計（對應程式內 reply_edges）| 非負整數 |
| 其餘欄位 | 同 PTT 版定義 | — |

### Sheet 2：Louvain全圖分群明細（模式 A）
含「sudo節點數」欄位（**恆為 0**）。

### Sheet 3：陣營內部分群明細（模式 B）
同 PTT 版。

### Sheet 4：節點明細
「是否sudo節點」欄位**恆為 False**。

### Sheet 5：sudo互動明細
**策略 A**：無回覆主留言且主留言者有 P/N 時，於 Q／Louvain **之後** 列出對 `__sudo__{{立委}}` 之連線（欄位含 sudo錨點、連向sudo次數、備註）。**不影響** Q 值。無資料則不寫入工作表。

---

## 本次執行結果摘要

| 立委 | 整體對立Q | 用戶數 | 自動群數 | 支持同溫層 | 反對同溫層 | 混戰區 | 無回覆主串 | 回覆邊 |
|------|:---------:|:------:|:--------:|:---------:|:---------:|:------:|:---------:|:------:|
{summary_table}

---

*本文件由 `yt_modularity_full.py` 自動生成，每次執行後自動覆蓋更新。*
*群組定性門檻：支持 ≥70%、反對 ≤30%、其餘混戰區。*
*情感聚合：多數決，平局給 NEGATIVE。*
"""

    out.write_text(md, encoding="utf-8")
    logger.info(f"README 已輸出：{out}")
    print(f"[OK] README 已儲存至：{out}")


# ══════════════════════════════════════════════════════════════════════════════
# CLI 入口
# ══════════════════════════════════════════════════════════════════════════════

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="YT Modularity 分析（各立委獨立建圖，無虛擬立委節點，含 Louvain 分群）"
    )
    p.add_argument("--targets", nargs="+", default=None)
    p.add_argument(
        "--backup-dir",
        default=None,
        help="YT 爬蟲 JSON 根目錄（預設 backend/backups/data/youtube，內含 legislator/）",
    )
    p.add_argument(
        "--labeled-dir",
        default=None,
        help="已標註用戶情感 JSON 目錄（預設 backend/backups/labeled/yt）",
    )
    p.add_argument("--sentiment-dir", default=None, help=argparse.SUPPRESS)
    p.add_argument(
        "--channel-fallback",
        action="store_true",
        help="啟用頻道政治傾向補齊（預設關閉，僅使用標註檔 P/N）",
    )
    p.add_argument(
        "--channel-map",
        default=None,
        help="頻道關鍵字 JSON（預設 analytics/modularit_eigenvactor/data/yt_channel_kmt_dpp_map.json）",
    )
    p.add_argument("--output", default=DEFAULT_OUTPUT)
    p.add_argument(
        "--reply-only-graph",
        action="store_true",
        help="不建立影片層級錨點（僅回覆鏈建邊，行為同舊版；Louvain 易呈星狀小群、Q 偏高）",
    )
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

    labeled_dir = _resolve(args.labeled_dir)
    if labeled_dir is None and getattr(args, "sentiment_dir", None):
        labeled_dir = _resolve(args.sentiment_dir)
    ch_map = _resolve(args.channel_map)
    analyzer = YTModularityAnalyzer(
        backup_dir=_resolve(args.backup_dir),
        labeled_dir=labeled_dir,
        use_channel_fallback=bool(getattr(args, "channel_fallback", False)),
        channel_map_path=ch_map,
        use_video_anchors=not bool(getattr(args, "reply_only_graph", False)),
    )

    print("\n" + "=" * 60)
    print("YouTube Modularity 分析（各立委獨立建圖 + Louvain 分群）")
    print("=" * 60)

    results = analyzer.analyze_all_legislators(args.targets)
    if not results:
        print("\n[ERROR] 無任何有效分析結果")
        return

    print(f"\n成功分析 {len(results)} 位立委：")
    print(
        f"{'立委':<10} {'對立度Q':>10} {'全圖群數':>8} {'用戶數':>6} "
        f"{'無回覆主串':>8} {'回覆邊':>8}"
    )
    print("-" * 62)
    for leg, r in sorted(results.items(), key=lambda x: x[1].get("modularity", 0), reverse=True):
        bs  = r.get("build_stats", {})
        n_c = r.get("louvain_summary", {}).get("全圖無標籤_群組總數", "-")
        print(
            f"{leg:<10} "
            f"{r.get('modularity', 0):>+10.6f} "
            f"{str(n_c):>8} "
            f"{r.get('num_nodes', 0):>6} "
            f"{bs.get('main_no_reply_threads', 0):>8} "
            f"{bs.get('reply_edges', 0):>8}"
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