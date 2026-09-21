# -*- coding: utf-8 -*-
from flask import Blueprint, request, jsonify
from src.politicians import db  # 💡 核心修改：直接引入學長專案已建立的資料庫連線
import time
from datetime import datetime, timedelta
import os
import re
from collections import defaultdict

election_app = Blueprint('election', __name__)

# ============================================================
# 【新增功能區】動態選舉分析邏輯 (你的新功能)
# ============================================================
COLLECTION_NAME = "mayoral_comments"  # 你的逐筆留言資料表
TIME_SERIES_START_DATE = "2026-06-01"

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

def calculate_all_data(db_col, candidate_names, days):
    try:
        days_int = int(days)
        cutoff = datetime.now() - timedelta(days=days_int)
    except (TypeError, ValueError):
        cutoff = datetime(2000, 1, 1)

    query = {FIELD["date"]: {"$ne": None, "$gte": cutoff}}
    projection = {
        "_id": 0, FIELD["source_id"]: 1, FIELD["userid"]: 1, FIELD["username"]: 1,
        FIELD["platform"]: 1, FIELD["target"]: 1, FIELD["stance"]: 1,
        FIELD["date"]: 1, FIELD["emotion"]: 1, FIELD["county"]: 1,
    }

    cursor = db_col.find(query, projection).sort([(FIELD["date"], 1)])

    county_stance_comments = defaultdict(lambda: defaultdict(int))
    county_total_comments = defaultdict(int)
    candidate_to_county = {}

    platform_target_voters = defaultdict(lambda: defaultdict(lambda: {"positive": 0, "negative": 0, "neutral": 0}))
    platform_support_users = defaultdict(lambda: defaultdict(set))
    platform_id_basis = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))  
    emotion_stats = defaultdict(lambda: {"positive": 0, "negative": 0, "neutral": 0})
    by_candidate_day = defaultdict(lambda: defaultdict(lambda: {"total_comments": 0, "positive": 0, "negative": 0, "neutral": 0, "new_users": 0}))

    global_users = set()                                              
    seen_users_per_candidate = defaultdict(set)                       
    total_area_comments = 0

    for doc in cursor:
        total_area_comments += 1

        stance_raw = strip_brackets(doc.get(FIELD["stance"]))
        target_raw = strip_brackets(doc.get(FIELD["target"]))
        county = strip_brackets(doc.get(FIELD["county"])) or "未知縣市"
        platform = str(doc.get(FIELD["platform"]) or "unknown").strip().lower()
        emotion = str(doc.get(FIELD["emotion"]) or "neutral").strip().lower()
        date_str = normalize_date(doc.get(FIELD["date"]))

        uid = doc.get(FIELD["userid"])
        sid = doc.get(FIELD["source_id"])
        id_basis = "user_id" if uid else ("document_id" if sid else None)
        identity = uid or sid
        user_key = f"{platform}::{identity}" if identity else None
        
        if user_key: global_users.add(user_key)

        sentiment = "positive" if emotion in POSITIVE_EMOTIONS else "negative" if emotion in NEGATIVE_EMOTIONS else "neutral"
        stance_cand = "中立/其他" if is_neutral(stance_raw) else stance_raw

        county_stance_comments[county][stance_cand] += 1
        county_total_comments[county] += 1

        if target_raw:
            candidate_to_county.setdefault(target_raw, county)
            platform_target_voters[target_raw][platform][sentiment] += 1
            emotion_stats[target_raw][sentiment] += 1

            if date_str and date_str >= TIME_SERIES_START_DATE:
                bucket = by_candidate_day[target_raw][date_str]
                bucket["total_comments"] += 1
                bucket[sentiment] += 1
                if user_key and user_key not in seen_users_per_candidate[target_raw]:
                    seen_users_per_candidate[target_raw].add(user_key)
                    bucket["new_users"] += 1

        if not is_neutral(stance_raw) and user_key:
            platform_support_users[stance_raw][platform].add(user_key)
            platform_id_basis[stance_raw][platform][id_basis] += 1

    county_breakdown_result = {}
    for county_name, stance_map in county_stance_comments.items():
        tot_c = county_total_comments.get(county_name, 0)
        breakdown = [
            {"candidate_name": cand if cand != "中立/其他" else "中立 / 未表態", "count": cnt, "percentage": round(cnt / tot_c * 100, 1) if tot_c else 0.0}
            for cand, cnt in stance_map.items()
        ]
        breakdown.sort(key=lambda x: x["count"], reverse=True)
        county_breakdown_result[county_name] = breakdown

    id_to_name = {v: k for k, v in CANDIDATE_NAME_TO_ID.items()}
    target_candidates = []
    for c in (candidate_names or []):
        c = strip_brackets(c)
        if c: target_candidates.append(id_to_name.get(c, c))
    target_candidates = sorted(set(target_candidates))

    if not target_candidates:
        all_cands = set(emotion_stats) | set(platform_target_voters)
        target_candidates = sorted(c for c in all_cands if c and not is_neutral(c))

    candidates_payload = []
    for name in target_candidates:
        em = emotion_stats.get(name, {"positive": 0, "negative": 0, "neutral": 0})
        pos, neg, neu = em["positive"], em["negative"], em["neutral"]
        cand_total = pos + neg + neu
        cand_county = candidate_to_county.get(name, "未知縣市")
        county_tot = county_total_comments.get(cand_county, 0)
        support_cnt = county_stance_comments.get(cand_county, {}).get(name, 0)
        p_voters = platform_target_voters.get(name, {})

        def _platform_stat(p_key):
            d = p_voters.get(p_key, {})
            p_pos, p_neg, p_neu = d.get("positive", 0), d.get("negative", 0), d.get("neutral", 0)
            return {"positive": p_pos, "negative": p_neg, "neutral": p_neu, "count": p_pos + p_neg + p_neu}

        p_breakdown_flat = {p: _platform_stat(p) for p in PLATFORMS}
        p_list = [{"platform": p, **_platform_stat(p)} for p in PLATFORMS]

        platform_user_counts = {}
        platform_count_basis = {}  
        for p in PLATFORMS:
            platform_user_counts[p] = len(platform_support_users.get(name, {}).get(p, set()))
            basis_counter = platform_id_basis.get(name, {}).get(p, {})
            platform_count_basis[p] = max(basis_counter, key=basis_counter.get) if basis_counter else "none"

        pn_total = pos + neg
        day_map = by_candidate_day.get(name, {})
        stats_points = []
        run_comments = run_pos = run_neg = run_users = 0
        for day in sorted(day_map):
            d = day_map[day]
            run_comments += d["total_comments"]
            run_pos += d["positive"]
            run_neg += d["negative"]
            run_users += d["new_users"]
            stats_points.append({
                "date": day, "total_count": run_comments, "unique_user_count": run_users,
                "positive": run_pos, "negative": run_neg, "neutral": run_comments - run_pos - run_neg,
                "daily_comments": d["total_comments"], "daily_users": d["new_users"],
            })

        candidates_payload.append({
            "id": CANDIDATE_NAME_TO_ID.get(name, name),
            "name": name, "county": cand_county, "positive": pos, "negative": neg, "neutral": neu, "total": cand_total,
            "net_sentiment": pos - neg, "positive_rate": round(pos / pn_total * 100, 1) if pn_total else 0,
            "support_count": support_cnt, "oppose_count": max(0, county_tot - support_cnt),
            "area_total_stance": county_tot, "support_rate": round(support_cnt / county_tot * 100, 1) if county_tot else 0,
            "platform_breakdown": p_breakdown_flat, "platforms": p_list, "platform_user_counts": platform_user_counts,
            "platform_count_basis": platform_count_basis, "platform_support_total": sum(platform_user_counts.values()),
            "time_series": stats_points, "visible": True,
        })

    return {
        "status": "success", "success": True, "data": candidates_payload,
        "county_stance_breakdown": county_breakdown_result,
        "statistics": {"total_candidates": len(candidates_payload), "total_area_comments": total_area_comments, "total_area_users": len(global_users)},
    }

# 💡 你的新功能 API
@election_app.route('/analysis', methods=['GET', 'POST', 'OPTIONS'])
def dynamic_election_analysis():
    if request.method == "OPTIONS":
        return jsonify({}), 200
    request_start = time.time()
    try:
        # 使用專案原本建立好的 db 連線
        if db is None:
            return jsonify({"status": "error", "success": False, "message": "資料庫連線不可用", "data": []}), 500

        # 取出專案留言的 Collection
        collection_new = db[COLLECTION_NAME]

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