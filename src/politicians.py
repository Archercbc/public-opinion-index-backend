#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
政治人物分析API藍圖
提供與立委分析相同的API格式，但讀取politicians集合
"""

from flask import Blueprint, jsonify, request
from pymongo import MongoClient
from datetime import datetime, timedelta
import logging
from config import CurrentConfig

# 設定日誌
logger = logging.getLogger(__name__)

# 創建藍圖
politicians_app = Blueprint('politicians', __name__)

# MongoDB連接
def get_mongodb_client():
    """獲取MongoDB客戶端"""
    try:
        client = MongoClient(CurrentConfig.MONGODB_URI)
        return client
    except Exception as e:
        logger.error(f"MongoDB連接失敗: {e}")
        return None

def get_politicians_collection():
    """獲取政治人物集合"""
    try:
        client = get_mongodb_client()
        if not client:
            return None
        db = client['legislator_recall']
        return db['politicians']
    except Exception as e:
        logger.error(f"獲取政治人物集合失敗: {e}")
        return None

def get_crawler_data_collection():
    """獲取爬蟲數據集合"""
    try:
        client = get_mongodb_client()
        if not client:
            return None
        db = client['legislator_recall']
        return db['crawler_data']
    except Exception as e:
        logger.error(f"獲取爬蟲數據集合失敗: {e}")
        return None

@politicians_app.route('/')
def get_politicians_list():
    """獲取所有政治人物列表"""
    try:
        collection = get_politicians_collection()
        if not collection:
            return jsonify({"error": "數據庫連接失敗"}), 500
        
        politicians = list(collection.find({}, {"name": 1, "target_type": 1, "last_updated": 1, "_id": 0}))
        
        return jsonify({
            "status": "success",
            "count": len(politicians),
            "politicians": politicians
        })
    except Exception as e:
        logger.error(f"獲取政治人物列表失敗: {e}")
        return jsonify({"error": str(e)}), 500

@politicians_app.route('/<name>')
def get_politician_detail(name):
    """獲取特定政治人物詳細資料"""
    try:
        collection = get_politicians_collection()
        if not collection:
            return jsonify({"error": "數據庫連接失敗"}), 500
        
        politician = collection.find_one({"name": name}, {"_id": 0})
        
        if not politician:
            return jsonify({"error": f"找不到政治人物: {name}"}), 404
        
        return jsonify({
            "status": "success",
            "politician": politician
        })
    except Exception as e:
        logger.error(f"獲取政治人物詳細資料失敗: {e}")
        return jsonify({"error": str(e)}), 500

@politicians_app.route('/<name>/data')
def get_politician_unified_data(name):
    """獲取政治人物統一數據API - 與立委API格式完全一致"""
    try:
        collection = get_politicians_collection()
        if not collection:
            return jsonify({"error": "數據庫連接失敗"}), 500
        
        # 獲取查詢參數
        days = request.args.get('days', 365, type=int)
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        include_pie_chart = request.args.get('include_pie_chart', 'true').lower() == 'true'
        include_time_series = request.args.get('include_time_series', 'true').lower() == 'true'
        include_word_cloud = request.args.get('include_word_cloud', 'true').lower() == 'true'
        include_emotion = request.args.get('include_emotion', 'true').lower() == 'true'
        
        # 查找政治人物
        politician = collection.find_one({"name": name}, {"_id": 0})
        
        if not politician:
            return jsonify({"error": f"找不到政治人物: {name}"}), 404
        
        # 計算日期範圍
        if start_date and end_date:
            start_dt = datetime.fromisoformat(start_date)
            end_dt = datetime.fromisoformat(end_date)
        else:
            end_dt = datetime.utcnow()
            start_dt = end_dt - timedelta(days=days)
        
        # 構建響應數據
        response_data = {
            "status": "success",
            "politician_name": name,
            "target_type": "politician",
            "date_range": {
                "start_date": start_dt.isoformat(),
                "end_date": end_dt.isoformat(),
                "days": (end_dt - start_dt).days
            },
            "last_updated": politician.get('last_updated'),
            "data": {}
        }
        
        # 基本統計數據
        if 'total_posts' in politician:
            response_data["data"]["total_posts"] = politician['total_posts']
        
        # 平台統計（圓餅圖數據）
        if include_pie_chart and 'platform_stats' in politician:
            response_data["data"]["platform_stats"] = politician['platform_stats']
        
        # 情感分析統計
        if include_emotion and 'sentiment_stats' in politician:
            response_data["data"]["sentiment_stats"] = politician['sentiment_stats']
        
        # 詞雲數據
        if include_word_cloud and 'wordcloud_data' in politician:
            response_data["data"]["wordcloud_data"] = politician['wordcloud_data']
        
        # 時間序列數據（如果需要的話，可以從crawler_data計算）
        if include_time_series:
            response_data["data"]["time_series"] = {
                "message": "時間序列數據需要從crawler_data計算，此功能待實現"
            }
        
        return jsonify(response_data)
        
    except Exception as e:
        logger.error(f"獲取政治人物統一數據失敗: {e}")
        return jsonify({"error": str(e)}), 500

@politicians_app.route('/stats')
def get_politicians_stats():
    """獲取政治人物統計概覽"""
    try:
        collection = get_politicians_collection()
        if not collection:
            return jsonify({"error": "數據庫連接失敗"}), 500
        
        # 統計總數
        total_count = collection.count_documents({})
        
        # 統計各平台分布
        platform_stats = {}
        sentiment_stats = {}
        
        politicians = list(collection.find({}, {"platform_stats": 1, "sentiment_stats": 1}))
        
        for politician in politicians:
            # 平台統計
            if 'platform_stats' in politician:
                for platform, count in politician['platform_stats'].items():
                    platform_stats[platform] = platform_stats.get(platform, 0) + count
            
            # 情感統計
            if 'sentiment_stats' in politician:
                for sentiment, count in politician['sentiment_stats'].items():
                    sentiment_stats[sentiment] = sentiment_stats.get(sentiment, 0) + count
        
        return jsonify({
            "status": "success",
            "total_politicians": total_count,
            "platform_distribution": platform_stats,
            "sentiment_distribution": sentiment_stats,
            "last_updated": datetime.utcnow().isoformat()
        })
        
    except Exception as e:
        logger.error(f"獲取政治人物統計失敗: {e}")
        return jsonify({"error": str(e)}), 500

@politicians_app.route('/<name>/raw-data')
def get_politician_raw_data(name):
    """獲取政治人物原始爬蟲數據"""
    try:
        crawler_collection = get_crawler_data_collection()
        if not crawler_collection:
            return jsonify({"error": "數據庫連接失敗"}), 500
        
        # 獲取查詢參數
        days = request.args.get('days', 365, type=int)
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        
        # 計算日期範圍
        if start_date and end_date:
            start_dt = datetime.fromisoformat(start_date)
            end_dt = datetime.fromisoformat(end_date)
        else:
            end_dt = datetime.utcnow()
            start_dt = end_dt - timedelta(days=days)
        
        # 查詢原始數據
        query = {
            "target": name,
            "target_type": "politician",
            "日期": {
                "$gte": start_dt.strftime("%Y-%m-%d"),
                "$lte": end_dt.strftime("%Y-%m-%d")
            }
        }
        
        raw_data = list(crawler_collection.find(query, {"_id": 0}).limit(1000))  # 限制1000筆避免過大
        
        return jsonify({
            "status": "success",
            "politician_name": name,
            "target_type": "politician",
            "date_range": {
                "start_date": start_dt.isoformat(),
                "end_date": end_dt.isoformat(),
                "days": (end_dt - start_dt).days
            },
            "count": len(raw_data),
            "raw_data": raw_data
        })
        
    except Exception as e:
        logger.error(f"獲取政治人物原始數據失敗: {e}")
        return jsonify({"error": str(e)}), 500

# 確保數據庫索引
def ensure_politicians_database_indexes():
    """確保政治人物集合的索引"""
    try:
        collection = get_politicians_collection()
        if not collection:
            return False
        
        # 創建索引
        collection.create_index("name", unique=True)
        collection.create_index("target_type")
        collection.create_index("last_updated")
        
        logger.info("政治人物集合索引創建成功")
        return True
    except Exception as e:
        logger.error(f"創建政治人物集合索引失敗: {e}")
        return False
