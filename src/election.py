from flask import Blueprint, request, jsonify
from src.politicians import db
import time
from datetime import datetime, timedelta
import random

election_app = Blueprint('election', __name__, url_prefix='/api/election')
@election_app.route('/analysis', methods=['GET'])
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