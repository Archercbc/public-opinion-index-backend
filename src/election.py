# -*- coding: utf-8 -*-
from flask import Blueprint, request, jsonify
from src.accessories import db  # 立委／政治人物仍用 legislator_recall
from src import accessories as _accessories
import time
from datetime import datetime, timedelta
import os
import re
from collections import defaultdict

election_app = Blueprint('election', __name__)

# ============================================================
# 【新增功能區】動態選舉分析邏輯 (你的新功能)
# ============================================================
# 縣市長資料在 Atlas 的 election 庫，不是 legislator_recall
ELECTION_DB_NAME = os.environ.get("ELECTION_MONGODB_DBNAME", "election")
COLLECTION_NAME = os.environ.get("ELECTION_COLLECTION", "mayoral_candidates")
TIME_SERIES_START_DATE = "2023-01-01"

FIELD = {
    "source_id": "source_id",
    "target": "target",
    "platform": "platform",
    "userid": "user_id",      
    "username": "user_name", 
    "date": "comment_date",
    "emotion": "emotion",
    "stance": "stance",
    "county": "city",
    "language": "language",
}

POSITIVE_EMOTIONS = {"trust", "joy", "anticipation"}
NEGATIVE_EMOTIONS = {"anger", "disgust", "fear", "sadness"}
NEUTRAL_STANCES = {"", "中立", "neutral", "中立/其他", "待人工檢查"}

CANDIDATE_NAME_TO_ID = {
    "蔣萬安": "chiang-wan-an", "沈伯洋": "pua-shen-po", "郭璽": "kuo-hsi", "蕭文乾": "hsiao-wen-chien",
    "李四川": "lee-sichuan", "蘇巧慧": "su-chiao-hui", "童子瑋": "tong-zi-wei", "謝國樑": "hsieh-kuo-liang",
    "黃世杰": "huang-shi-jie", "張善政": "chang-shan-cheng", "鄭朝方": "zheng-chao-fang", "徐欣瑩": "hsu-hsin-ying",
    "朱定瑀": "chu-ting-yu", "莊競程": "zhuang-jing-cheng", "高虹安": "kao-hung-an", "何志勇": "ho-chih-yung",
    "李貞秀": "lee-chen-hsiu", "陳品安": "chen-pin-an", "鍾東錦": "chung-tung-chin", "何欣純": "ho-hsin-chun",
    "江啟臣": "chiang-chi-chen", "洪麗華": "hung-li-hua", "陳素月": "chen-su-yueh", "魏平政": "wei-ping-cheng",
    "邱建富": "chiu-chien-fu", "陳重嘉": "chen-chung-chia",
    "溫世政": "wen-shih-cheng", "温世政": "wen-shih-cheng",
    "許淑華": "hsu-shu-hua", "劉建國": "liu-chien-kuo", "張嘉郡": "chang-chia-chun", "吳炳輝": "wu-ping-hui",
    "蔡易餘": "tsai-yi-yu", "吳品叡": "wu-pin-jui", "王美惠": "wang-mei-hui", "張啓楷": "chang-chi-kai",
    "黃宏成台灣阿成世界偉人財神總統": "huang-hong-cheng", "陳愷璜": "chen-kai-huang", "陳亭妃": "chen-ting-fei",
    "謝龍介": "hsieh-lung-chieh", "葉人文": "yeh-jen-wen", "蕭燐洪": "hsiao-lin-hung", "賴瑞隆": "lai-jui-lung",
    "柯志恩": "ko-chih-en", "張靜": "chang-ching", "王肇民": "wang-chao-min", "周春米": "chou-chun-mi",
    "蘇清泉": "su-ching-chuan", "林國漳": "lin-kuo-chang", "吳宗憲": "wu-tsung-hsien", "陳琬惠": "chen-wan-hui",
    "陳宏毅": "chen-hung-yi", "劉燦輝": "liu-tsan-hui", "游淑貞": "yu-shu-chen", "張峻": "chang-chun",
    "魏嘉賢": "wei-chia-hsien", "羅佩秦": "lo-pei-chin", "陳瑩": "chen-ying", "吳秀華": "wu-hsiu-hua",
    "劉櫂豪": "liu-chao-hao", "李吳穎智": "li-wu-ying-chih", "吳淑瑾": "wu-shu-chin", "陳振中": "chen-chen-chung",
    "葉竹林": "yeh-chu-lin", "周倪安": "chou-ni-an", "陳盡川": "chen-chin-chuan", "許智富": "hsu-chih-fu",
    "陳玉珍": "chen-yu-chen", "李文良": "lee-wen-liang", "洪和成": "hung-ho-cheng", "黃世團": "huang-shih-tuan",
    "張國威": "chang-kuo-wei", "梁文韜": "liang-wen-tao", "王忠銘": "wang-chung-ming", "曹爾元": "tsao-erh-yuan"
}

PLATFORMS = ["fb", "ptt", "threads", "youtube"]

def strip_brackets(value) -> str:
    if value is None:
        return ""
    return re.sub(r"[《》「」\"'\s\ufeff]", "", str(value)).strip()

def normalize_date(date_val) -> str:
    if not date_val:
        return ""
    if isinstance(date_val, datetime):
        return date_val.strftime("%Y-%m-%d")
    s = str(date_val).strip()
    m = re.search(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return s[:10]

def is_neutral(stance: str) -> bool:
    return (not stance) or (stance in NEUTRAL_STANCES)

def _pn_from_emotion(emotion) -> tuple:
    """把 emotion 計數字典折成正／負／中立。"""
    emotion = emotion or {}
    pos = sum(int(emotion.get(k, 0) or 0) for k in POSITIVE_EMOTIONS)
    neg = sum(int(emotion.get(k, 0) or 0) for k in NEGATIVE_EMOTIONS)
    total = sum(int(v or 0) for v in emotion.values() if isinstance(v, (int, float)))
    neu = max(0, total - pos - neg)
    return pos, neg, neu

def get_election_collection():
    """選舉頁專用：election.mayoral_candidates，不改動全站 legislator_recall。"""
    mongo_client = getattr(_accessories, "client", None)
    if mongo_client is None:
        return None
    return mongo_client[ELECTION_DB_NAME][COLLECTION_NAME]

def calculate_all_data(db_col, candidate_names, days):
    """讀 election.mayoral_candidates 的彙整文件，組成前端既有的 analysis JSON。"""
    try:
        days_int = int(days)
    except (TypeError, ValueError):
        days_int = 365
    cutoff = (datetime.now() - timedelta(days=days_int)).strftime("%Y-%m-%d")

    id_to_name = {v: k for k, v in CANDIDATE_NAME_TO_ID.items()}
    requested = []
    for raw in (candidate_names or []):
        name = strip_brackets(raw)
        if name:
            requested.append(id_to_name.get(name, name))
    requested = list(dict.fromkeys(requested))

    docs = list(db_col.find({}, {"_id": 0}))
    docs_by_name = {strip_brackets(d.get("name")): d for d in docs if d.get("name")}

    if requested:
        selected_names = requested
    else:
        selected_names = sorted(docs_by_name.keys())

    county_stance_comments = defaultdict(lambda: defaultdict(int))
    county_total_comments = defaultdict(int)
    total_area_comments = 0

    for doc in docs:
        county = strip_brackets(doc.get("constituency")) or "未知縣市"
        stance_map = doc.get("stance_stats") or {}
        for stance_name, cnt in stance_map.items():
            n = int(cnt or 0)
            county_stance_comments[county][strip_brackets(stance_name) or "中立/其他"] += n
            county_total_comments[county] += n
            total_area_comments += n

    county_breakdown_result = {}
    for county_name, stance_map in county_stance_comments.items():
        tot_c = county_total_comments.get(county_name, 0)
        breakdown = [
            {
                "candidate_name": cand if cand != "中立/其他" else "中立 / 未表態",
                "count": cnt,
                "percentage": round(cnt / tot_c * 100, 1) if tot_c else 0.0,
            }
            for cand, cnt in stance_map.items()
        ]
        breakdown.sort(key=lambda x: x["count"], reverse=True)
        county_breakdown_result[county_name] = breakdown

    candidates_payload = []
    for name in selected_names:
        doc = docs_by_name.get(name) or docs_by_name.get(name.replace("溫", "温")) or {}
        pos = int(doc.get("positive") or 0)
        neg = int(doc.get("negative") or 0)
        neu = int(doc.get("neutral") or 0)
        if not doc:
            em_pos, em_neg, em_neu = 0, 0, 0
        else:
            em_pos, em_neg, em_neu = _pn_from_emotion(doc.get("emotion_stats"))
            pos = pos or em_pos
            neg = neg or em_neg
            neu = neu or em_neu
        cand_total = pos + neg + neu
        cand_county = strip_brackets(doc.get("constituency")) or "未知縣市"
        county_tot = county_total_comments.get(cand_county, 0)
        support_cnt = int((doc.get("stance_stats") or {}).get(name) or 0)

        p_breakdown_flat = {}
        platform_user_counts = {}
        by_platform = {}
        for item in (doc.get("platform_stats") or []):
            p = str(item.get("platform") or "").strip().lower()
            if not p:
                continue
            p_pos, p_neg, p_neu = _pn_from_emotion(item.get("emotion"))
            by_platform[p] = {
                "positive": p_pos,
                "negative": p_neg,
                "neutral": p_neu,
                "count": int(item.get("total") or (p_pos + p_neg + p_neu)),
            }
            platform_user_counts[p] = int(item.get("unique_users") or 0)
        for p in PLATFORMS:
            p_breakdown_flat[p] = by_platform.get(p, {"positive": 0, "negative": 0, "neutral": 0, "count": 0})
            platform_user_counts.setdefault(p, 0)
        p_list = [{"platform": p, **p_breakdown_flat[p]} for p in PLATFORMS]

        stats_points = []
        run_comments = run_pos = run_neg = 0
        rows = sorted(doc.get("time_series_stats") or [], key=lambda r: normalize_date(r.get("date")))
        for row in rows:
            day = normalize_date(row.get("date"))
            if not day or day < cutoff or day < TIME_SERIES_START_DATE:
                continue
            d_pos, d_neg, _d_neu = _pn_from_emotion(row.get("emotion"))
            daily = int(row.get("total") or (d_pos + d_neg + _d_neu))
            run_comments += daily
            run_pos += d_pos
            run_neg += d_neg
            stats_points.append({
                "date": day,
                "total_count": run_comments,
                "unique_user_count": 0,
                "positive": run_pos,
                "negative": run_neg,
                "neutral": max(0, run_comments - run_pos - run_neg),
                "daily_comments": daily,
                "daily_users": 0,
                "sentiment_counts": {"positive": run_pos, "negative": run_neg},
            })

        pn_total = pos + neg
        candidates_payload.append({
            "id": CANDIDATE_NAME_TO_ID.get(name, name),
            "name": name,
            "county": cand_county,
            "positive": pos,
            "negative": neg,
            "neutral": neu,
            "total": cand_total or int(doc.get("total_posts") or 0),
            "net_sentiment": pos - neg,
            "positive_rate": round(pos / pn_total * 100, 1) if pn_total else 0,
            "support_count": support_cnt,
            "oppose_count": max(0, county_tot - support_cnt),
            "area_total_stance": county_tot,
            "support_rate": round(support_cnt / county_tot * 100, 1) if county_tot else 0,
            "platform_breakdown": p_breakdown_flat,
            "platforms": p_list,
            "platform_user_counts": platform_user_counts,
            "platform_count_basis": {p: "unique_users" for p in PLATFORMS},
            "platform_support_total": sum(platform_user_counts.values()),
            "time_series": stats_points,
            "time_series_stats": {"stats_points": stats_points},
            "visible": True,
        })

    return {
        "status": "success",
        "success": True,
        "data": candidates_payload,
        "county_stance_breakdown": county_breakdown_result,
        "statistics": {
            "total_candidates": len(candidates_payload),
            "total_area_comments": total_area_comments,
            "total_area_users": 0,
        },
    }

# 💡 你的新功能 API
@election_app.route('/analysis', methods=['GET', 'POST', 'OPTIONS'])
def dynamic_election_analysis():
    if request.method == "OPTIONS":
        return jsonify({}), 200
    request_start = time.time()
    try:
        collection_new = get_election_collection()
        if collection_new is None:
            return jsonify({"status": "error", "success": False, "message": "資料庫連線不可用", "data": []}), 500

        if request.method == "POST":
            body = request.get_json(force=True, silent=True) or {}
            candidate_names = body.get("candidate_names") or body.get("candidates") or []
            days = str(body.get("days", 365))
        else:
            raw = request.args.get("candidates") or request.args.get("candidate_names") or ""
            candidate_names = [c.strip() for c in raw.split(",") if c.strip()]
            days = str(request.args.get("days", 365))

        result = calculate_all_data(collection_new, candidate_names, days)
        print(f"⚡ [動態選舉分析 API 成功] 費時: {time.time() - request_start:.4f}s")
        return jsonify(result)
    except Exception as e:
        print(f"❌ [選舉分析 API 錯誤]: {e}")
        return jsonify({"status": "error", "success": False, "message": str(e), "data": []}), 500


# ============================================================
# 【保留舊版區】學長的程式碼 (完整保留供舊版測試使用)
# ============================================================
@election_app.route('/analysis_old', methods=['GET'])
def get_election_analysis_data():
    """獲取選舉分析數據 - 簡化版本，直接返回候選人數據"""
    try:
        # 計時開始
        api_start_time = time.time()
        
        # 獲取查詢參數
        days = request.args.get('days', '365')
        candidates_param = request.args.get('candidates', '')
        
        # 驗證數據庫連接
        if db is None:
            return jsonify({"error": "數據庫連接不可用", "code": "DATABASE_UNAVAILABLE"}), 500
        
        # 解析候選人名單
        if not candidates_param:
            return jsonify({"error": "缺少候選人名單參數", "code": "MISSING_CANDIDATES"}), 400
        
        candidate_names = [name.strip() for name in candidates_param.split(',') if name.strip()]
        if not candidate_names:
            return jsonify({"error": "候選人名單不能為空", "code": "EMPTY_CANDIDATES"}), 400
        
        # 初始化結果
        result = {
            "candidates": [],
            "total_records": 0,
            "api_response_time": f"{time.time() - api_start_time:.2f}秒"
        }
        
        # 從數據庫獲取候選人數據 - 直接返回，不重新組織
        candidates_data = []
        politicians_col = db['politicians']
        
        for candidate_name in candidate_names:
            # 查詢數據庫獲取分析數據
            politician_data = politicians_col.find_one({'name': candidate_name})
            
            if politician_data:
                # 直接使用 MongoDB 的原始數據結構
                candidate_data = {
                    'name': candidate_name,
                    'id': candidate_name.replace(' ', '_').lower(),
                    'positive': politician_data.get('positive', 0),
                    'negative': politician_data.get('negative', 0),
                    'total_posts': politician_data.get('total_posts', 0),
                    'total_likes': politician_data.get('total_likes', 0),
                    'total_comments': politician_data.get('total_comments', 0),
                    'sentiment_score': politician_data.get('sentiment_score', 0),
                    'time_series_stats': politician_data.get('time_series_stats', {}),
                    'emotion_analysis': politician_data.get('emotion_analysis', {}),
                    'wordcloud_data': politician_data.get('wordcloud_data', [])
                }
            candidates_data.append(candidate_data)
        
        result["candidates"] = candidates_data
        result["total_records"] = len(candidates_data)
        
        # 添加前端需要的統計數據
        total_positive = sum(candidate.get('positive', 0) for candidate in candidates_data)
        total_negative = sum(candidate.get('negative', 0) for candidate in candidates_data)
        
        result["statistics"] = {
            "total_candidates": len(candidates_data),
            "total_sentiment": total_positive + total_negative,
            "average_sentiment": (total_positive + total_negative) / len(candidates_data) if candidates_data else 0
        }
        
        # 添加調試信息
        print(f"🔍 選舉分析數據返回:")
        for candidate in candidates_data:
            print(f"  {candidate['name']}: positive={candidate['positive']}, negative={candidate['negative']}")
            if candidate.get('time_series_stats'):
                print(f"    有時間序列數據: {list(candidate['time_series_stats'].keys())}")
        
        return jsonify({
            "success": True,
            "data": result
        })
        
    except Exception as e:
        print(f"❌ 選舉分析數據獲取失敗: {str(e)}")
        return jsonify({
            "success": False,
            "error": f"獲取選舉分析數據失敗: {str(e)}",
            "code": "ELECTION_ANALYSIS_ERROR"
        }), 500