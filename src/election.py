import re
import time
from datetime import datetime, date, timedelta, timezone
from collections import defaultdict
from flask import Blueprint, request, jsonify

# ============================================================
# 保留學長的架構：引入共用的 db，不需要自己寫 MONGO_URI 連線
# ============================================================
from src.politicians import db


# 建立 Blueprint (保留學長的設定)
election_app = Blueprint('election', __name__, url_prefix='/api/election')

# ============================================================
# 這裡放入你 election_backend_2.py 的常數與輔助函式
# ============================================================
TIME_SERIES_START_DATE = "2026-06-01"

# 2026 縣市長選舉民調封關：投票日前十日起，至投票結束（台灣時間）
TW_TZ = timezone(timedelta(hours=8))
POLL_BLACKOUT_START = datetime(2026, 11, 18, 0, 0, tzinfo=TW_TZ)
POLL_BLACKOUT_END = datetime(2026, 11, 29, 0, 0, tzinfo=TW_TZ)


def is_poll_blackout():
    now = datetime.now(TW_TZ)
    return POLL_BLACKOUT_START <= now < POLL_BLACKOUT_END

FIELD = {
    "target": "target",
    "platform": "platform",
    "date": "留言日期",
    "emotion": "情緒",
    "stance": "立場判斷",
    "county": "縣市",
    "username": "user_name", 
}

POSITIVE_EMOTIONS = {"trust", "joy", "anticipation"}
NEGATIVE_EMOTIONS = {"anger", "disgust", "fear", "sadness"}
NEUTRAL_EMOTIONS = {"surprise", "neutral"}

CANDIDATE_NAME_TO_ID = {
    "蔣萬安": "chiang-wan-an", "沈伯洋": "pua-shen-po", "郭璽": "kuo-hsi", "蕭文乾": "hsiao-wen-chien",
    "李四川": "lee-sichuan", "蘇巧慧": "su-chiao-hui", "童子瑋": "tong-zi-wei", "謝國樑": "hsieh-kuo-liang",
    "黃世杰": "huang-shi-jie", "張善政": "chang-shan-cheng", "鄭朝方": "zheng-chao-fang", "徐欣瑩": "hsu-hsin-ying",
    "朱定瑀": "chu-ting-yu", "莊競程": "zhuang-jing-cheng", "高虹安": "kao-hung-an", "何志勇": "ho-chih-yung",
    "李貞秀": "lee-chen-hsiu", "陳品安": "chen-pin-an", "鍾東錦": "chung-tung-chin", "何欣純": "ho-hsin-chun",
    "江啟臣": "chiang-chi-chen", "洪麗華": "hung-li-hua", "陳素月": "chen-su-yueh", "魏平政": "wei-ping-cheng",
    "邱建富": "chiu-chien-fu", "陳重嘉": "chen-chung-chia", "溫世政": "wen-shih-cheng", "温世政": "wen-shih-cheng",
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

# 輔助函式：強制清除不可見字元與括號，避免比對失敗
def strip_brackets_local(value) -> str:
    if value is None:
        return ""
    return re.sub(r"[《》「」\"'\s\ufeff]", "", str(value)).strip()

def normalize_date(date_val) -> str:
    if date_val is None or date_val == "":
        return ""
    if isinstance(date_val, (datetime, date)):
        return date_val.strftime("%Y-%m-%d")

    s = str(date_val).strip()
    match = re.search(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if match:
        return f"{match.group(1)}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
    return s[:10] if len(s) >= 10 else s

# ============================================================
# 核心運算邏輯 (全重構版：直接讀取預先計算好的 MongoDB 雲端數據)
# ============================================================
def calculate_all_data(db_instance, candidate_names, days):
    # ⚠️ 切換到正確的資料庫與集合
    election_db = db_instance.client["election"]
    collection = election_db["mayoral_candidates"]
    
    # 1. 處理時間範圍
    try:
        days_int = int(days)
    except:
        days_int = 365
    cutoff_date = (datetime.now() - timedelta(days=days_int)).strftime("%Y-%m-%d")
    
    # 直接抓取所有預先算好的候選人資料
    raw_docs = list(collection.find({}))
    
    # 2. 處理傳入的過濾條件 (加入強力去雜訊邏輯)
    clean_req = [strip_brackets_local(c) for c in (candidate_names or []) if strip_brackets_local(c)]
    target_candidates = []
    
    # 嘗試取得全域的 CANDIDATE_NAME_TO_ID，若無則給空字典防呆
    cand_map = globals().get('CANDIDATE_NAME_TO_ID', {})
    
    if clean_req:
        for c in clean_req:
            found = False
            for k, v in cand_map.items():
                if v == c or k == c:
                    target_candidates.append(k)
                    found = True
                    break
            if not found:
                target_candidates.append(c)
    else:
        target_candidates = [doc.get("name") for doc in raw_docs]

    target_candidates = list(set(target_candidates))
    
    # 3. 預計算縣市總合數據 (用於圓餅圖的得票率分母與區域排名)
    county_stance_comments = defaultdict(lambda: defaultdict(int))
    county_total_comments = defaultdict(int)
    total_area_comments = 0
    total_area_users = 0
    
    
    for doc in raw_docs:
        county = doc.get("constituency", "未知縣市")
        total_posts = doc.get("total_posts", 0)
        county_total_comments[county] += total_posts
        total_area_comments += total_posts
        total_area_users += total_posts 
        
        stances = doc.get("stance_stats", {})
        for target_name, count in stances.items():
            s_name = target_name if target_name not in ["中立", "neutral", ""] else "中立/未表態"
            county_stance_comments[county][s_name] += count

    # 產生縣市佔比結構 (加入最大餘數法保證 100%)
    county_breakdown_result = {}
    county_valid_votes = {} # 紀錄各縣市的「有效總票數」(只含本次目標候選人)

    for county_name, stance_map in county_stance_comments.items():
        # 1. 算出有效分母：只加總「本次查詢的目標候選人」，徹底排除雜訊
        valid_cands_counts = {c: stance_map.get(c, 0) for c in target_candidates}
        valid_votes = sum(valid_cands_counts.values())
        county_valid_votes[county_name] = valid_votes
        
        # 2. 為了保證加總絕對是 100.0%，使用最大餘數法 (Largest Remainder Method)
        cand_pcts = {}
        if valid_votes > 0:
            # 先算精確到小數點後多位的百分比
            exact_pcts = {c: (cnt / valid_votes) * 100 for c, cnt in valid_cands_counts.items()}
            # 取小數第一位的整數部分
            floored_pcts = {c: int(pct * 10) / 10.0 for c, pct in exact_pcts.items()}
            # 計算被捨去的餘數
            remainders = {c: exact_pcts[c] - floored_pcts[c] for c in target_candidates}
            
            # 計算差了幾個 0.1 才會到 100.0
            current_sum = sum(floored_pcts.values())
            diff = int(round((100.0 - current_sum) * 10))
            
            # 依餘數大小排序，把缺的 0.1 優先補給餘數最大的人
            sorted_remainders = sorted(remainders.items(), key=lambda x: x[1], reverse=True)
            for i in range(diff):
                c = sorted_remainders[i][0]
                floored_pcts[c] = round(floored_pcts[c] + 0.1, 1)
                
            cand_pcts = floored_pcts
        else:
            cand_pcts = {c: 0.0 for c in target_candidates}

        breakdown = []
        for cand in target_candidates:
            cnt = valid_cands_counts.get(cand, 0)
            if cnt > 0 or cand_pcts.get(cand, 0.0) > 0:
                breakdown.append({
                    "candidate_name": cand,
                    "count": cnt,
                    "percentage": cand_pcts.get(cand, 0.0),
                    "is_neutral": False
                })
        
        # 處理中立與未表態 (獨立出來不參與 100%)
        neutral_cnt = sum(cnt for cand, cnt in stance_map.items() if cand in ["中立/未表態", "中立", "neutral", ""])
        if neutral_cnt > 0:
            breakdown.append({
                "candidate_name": "中立/未表態",
                "count": neutral_cnt,
                "percentage": 0.0,
                "is_neutral": True
            })
            
        breakdown.sort(key=lambda x: (x.get("is_neutral", False), -x["count"]))
        county_breakdown_result[county_name] = breakdown

    # 定義細分情緒對應表
    POSITIVE_KEYS = ["trust", "joy", "anticipation", "信任", "喜悅", "預期"]
    NEGATIVE_KEYS = ["anger", "disgust", "fear", "sadness", "憤怒", "厭惡", "恐懼", "悲傷"]

    # 4. 組裝前端需要的各候選人詳細數據
    candidates_payload = []
    for name in target_candidates:
        if not name:
            continue
            
        doc = next((d for d in raw_docs if d.get("name") == name), None)
        if not doc:
            continue
            
        cand_county = doc.get("constituency", "未知縣市")
        pos = doc.get("positive", 0)
        neg = doc.get("negative", 0)
        neu = doc.get("neutral", 0)
        cand_total_comments = doc.get("total_posts", 0)
        
        net_sentiment = pos - neg
        pn_total = pos + neg
        positive_rate = round(pos / pn_total * 100, 1) if pn_total > 0 else 0
        
        # 處理平台數據
        p_voters = { "fb": {}, "ptt": {}, "threads": {}, "youtube": {} }
        platform_user_counts = { "fb": 0, "ptt": 0, "threads": 0, "youtube": 0 }
        
        # 🔥 核心修改：初始化支持與反對票數
        support_cnt = 0
        oppose_cnt = 0
        
        for p_stat in doc.get("platform_stats", []):
            plat_name = str(p_stat.get("platform", "")).lower()
            if plat_name not in p_voters:
                p_voters[plat_name] = {}
                platform_user_counts[plat_name] = 0
                
            p_em = p_stat.get("emotion", {})
            p_st = p_stat.get("stance", {})
            
            plat_pos = sum(p_em.get(k, 0) for k in POSITIVE_KEYS)
            plat_neg = sum(p_em.get(k, 0) for k in NEGATIVE_KEYS)
            plat_neu = p_stat.get("total", 0) - plat_pos - plat_neg
            if plat_neu < 0: plat_neu = 0
            
            p_voters[plat_name] = {
                "positive": plat_pos,
                "negative": plat_neg,
                "neutral": plat_neu,
                "count": p_stat.get("total", 0)
            }
            
            # 🔥 核心修改：精準分類 Target=A 時的各種 stance
            platform_user_counts[plat_name] = p_st.get(name, 0)
            
            for stance_name, count in p_st.items():
                stance_clean = str(stance_name).strip()
                # 如果立場 = Target 自己 (支持)
                if stance_clean == name:
                    support_cnt += count
                # 如果立場 != Target，且不是中立 (代表反對/支持別人)
                elif stance_clean.lower() not in ["中立", "neutral", "", "中立/未表態", "none"]:
                    oppose_cnt += count

        p_breakdown_flat = {}
        p_list = []
        for default_p in ["fb", "ptt", "threads", "youtube"]:
            d_stat = p_voters.get(default_p, {"positive": 0, "negative": 0, "neutral": 0, "count": 0})
            p_breakdown_flat[default_p] = d_stat
            p_list.append({"platform": default_p, **d_stat})

        # 🔥 核心修改：使用「全縣市」的數據來精準計算支持與反對
        # 支持數：該候選人在該縣市拿到的總票數
        support_cnt = county_stance_comments.get(cand_county, {}).get(name, 0)
        
        # 該縣市有效總票數 (也就是 A+B+C+D 的總和，剛才算好的)
        valid_county_stance = county_valid_votes.get(cand_county, 0)
        
        # 反對數：縣市有效總票數 - 自己的票 (等於投給其他所有對手的總和)
        oppose_cnt = max(0, valid_county_stance - support_cnt)
        
        # 得票率：保證同縣市所有候選人加起來剛好 100%
        support_rate = round(support_cnt / valid_county_stance * 100, 1) if valid_county_stance > 0 else 0
        
        county_tot_c = sum(county_stance_comments.get(cand_county, {}).values()) # 包含中立的真實留言總量(留著備用)
        
        # 處理時間軸
        stats_points = []
        running_comments, running_pos, running_neg = 0, 0, 0
        
        sorted_ts = sorted(doc.get("time_series_stats", []), key=lambda x: x.get("date", ""))
        for ts in sorted_ts:
            ts_date = ts.get("date")
            ts_tot = ts.get("total", 0)
            ts_em = ts.get("emotion", {})
            
            d_pos = sum(ts_em.get(k, 0) for k in POSITIVE_KEYS)
            d_neg = sum(ts_em.get(k, 0) for k in NEGATIVE_KEYS)
            
            running_comments += ts_tot
            running_pos += d_pos
            running_neg += d_neg
            
            if ts_date and ts_date >= cutoff_date:
                stats_points.append({
                    "date": ts_date,
                    "total_count": running_comments,
                    "unique_user_count": running_comments, 
                    "positive": running_pos,
                    "negative": running_neg,
                    "neutral": running_comments - running_pos - running_neg,
                    "daily_comments": ts_tot,
                    "daily_users": ts_tot
                })

        # 回傳對應的英文 ID
        cid = cand_map.get(name, name)
        
        candidates_payload.append({
            "id": cid,
            "name": name,
            "county": cand_county,
            "positive": pos,
            "negative": neg,
            "neutral": neu,
            "total": cand_total_comments,
            "net_sentiment": net_sentiment,
            "positive_rate": positive_rate,
            "support_count": support_cnt,   # ⬅️ 這裡現在只包含真正的「支持」票
            "oppose_count": oppose_cnt,     # ⬅️ 這裡現在只包含真正的「反對/挺別人」票
            "area_total_stance": county_tot_c,
            "support_rate": support_rate,   # ⬅️ 這裡的分母已經把「中立」踢掉了
            
            "platform_breakdown": p_breakdown_flat,
            "platforms": p_list,
            "platform_user_counts": platform_user_counts,
            "platform_support_total": support_cnt,
            
            "time_series": stats_points,
            "visible": True
        })

    return {
        "success": True,
        "data": candidates_payload,
        "county_stance_breakdown": county_breakdown_result,
        "statistics": {
            "total_candidates": len(candidates_payload),
            "total_area_comments": total_area_comments,
            "total_area_users": total_area_users
        }
    }

# ============================================================
# API 路由：結合學長的錯誤處理與你的強大分析邏輯
# ============================================================
# 擴增 methods 以支援你原本的 POST 與 OPTIONS
@election_app.route('/analysis', methods=['GET', 'POST', 'OPTIONS'])
def get_election_analysis_data():
    """獲取選舉分析數據 - 完整重構版整合"""
    if request.method == 'OPTIONS':
        return jsonify({}), 200

    if is_poll_blackout():
        return jsonify({
            "success": False,
            "error": "2026 縣市長選舉民調封關中，相關數據暫不公開",
            "code": "POLL_BLACKOUT",
            "blackout_end": POLL_BLACKOUT_END.isoformat()
        }), 403

    try:
        api_start_time = time.time()
        
        # 1. 保留學長的資料庫驗證
        if db is None:
            return jsonify({"error": "數據庫連接不可用", "code": "DATABASE_UNAVAILABLE"}), 500
        
        # 2. 處理參數 (同時支援 GET 與 POST)
        if request.method == "POST":
            body = request.get_json(force=True, silent=True) or {}
            candidates_param = body.get("candidate_names") or body.get("candidates") or []
            if isinstance(candidates_param, list):
                candidate_names = candidates_param
            else:
                candidate_names = [c.strip() for c in str(candidates_param).split(",") if c.strip()]
            days = str(body.get("days", 365))
        else:
            candidates_str = request.args.get('candidates', '')
            candidate_names = [name.strip() for name in candidates_str.split(',') if name.strip()]
            days = request.args.get('days', '365')
            
        # 3. 呼叫你強大的聚合邏輯 (傳入學長的 db)
        result = calculate_all_data(db, candidate_names, days)
        
        # 4. 保留學長的 Debug 列印風格
        print(f"🔍 選舉分析數據返回: 費時 {time.time() - api_start_time:.2f}秒")
        
        # 回傳你原本精心設計的結構
        return jsonify(result)
        
    except Exception as e:
        print(f"❌ 選舉分析數據獲取失敗: {str(e)}")
        # 保留學長的錯誤回傳格式
        return jsonify({
            "success": False,
            "error": f"獲取選舉分析數據失敗: {str(e)}",
            "code": "ELECTION_ANALYSIS_ERROR"
        }), 500