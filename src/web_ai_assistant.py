"""
Web AI 助手 API
專門處理網站導覽、學習進度、學習計畫等功能
整合用戶管理、內容過濾、搜尋引擎等功能
"""

from flask import Blueprint, request, jsonify, session
import logging
from datetime import datetime
from typing import Dict, Any, List, Optional
import requests
import json
import os
import uuid

# 導入自定義模組
from .services.ai_data_manager import AiDataManager
from .services.content_filter import ContentFilter
from .services.search_integration import SearchIntegration
from .services.payment_service import PaymentService

# 創建藍圖
web_ai_bp = Blueprint('web_ai', __name__, url_prefix='/web-ai')

# 設置日誌
logger = logging.getLogger(__name__)

class WebAiAssistant:
    """Web AI 助手服務"""
    
    def __init__(self):
        # Gemini API 配置
        self.gemini_api_url = "https://generativelanguage.googleapis.com/v1/models/gemini-pro:generateContent"
        self.gemini_api_key = os.getenv('GEMINI_API_KEY', '')
        
        # 初始化服務
        self.data_manager = AiDataManager()
        self.content_filter = ContentFilter()
        self.search_integration = SearchIntegration()
        self.payment_service = PaymentService()
        
        # 網站知識庫
        self.website_knowledge = self._load_website_knowledge()
        
        # 檢查API配置
        self._check_api_config()
    
    def _check_api_config(self):
        """檢查API配置"""
        if not self.gemini_api_key:
            logger.warning("Gemini API Key 未配置，將使用模擬回應")
    
    def _load_website_knowledge(self) -> Dict[str, Any]:
        """加載網站知識庫"""
        return {
            'website_name': 'Legislative Recall 立委罷免數據分析平台',
            'description': '這是一個專門分析台灣立委在各大社群平台的討論數據、情緒分析、聲量趨勢的網站',
            'features': [
                {
                    'name': '文字雲分析',
                    'description': '顯示立委討論中的熱門關鍵詞，幫助了解公眾關注焦點',
                    'usage': '點擊立委頁面可查看其文字雲，了解討論熱點'
                },
                {
                    'name': '情緒分析',
                    'description': '分析網友對立委的情感傾向，包括憤怒、悲傷、高興等情緒',
                    'usage': '查看情緒分布圖表，了解公眾情感變化'
                },
                {
                    'name': '聲量趨勢',
                    'description': '追蹤立委在各平台的討論熱度變化',
                    'usage': '觀察聲量曲線，了解討論熱度趨勢'
                },
                {
                    'name': '多平台數據',
                    'description': '整合PTT、YouTube、Threads等平台的討論數據',
                    'usage': '比較不同平台的討論特點和熱度'
                },
                {
                    'name': '立委檔案',
                    'description': '提供立委的基本資訊、討論數據、情緒分析等',
                    'usage': '點擊立委姓名查看詳細檔案'
                }
            ],
            'data_sources': [
                'PTT 政治版討論',
                'YouTube 政治相關影片評論',
                'Threads 政治討論',
                '新聞媒體報導'
            ],
            'analysis_capabilities': [
                '關鍵詞提取和文字雲生成',
                '情感分析和情緒分類',
                '聲量計算和趨勢分析',
                '跨平台數據整合',
                '時間序列分析',
                '熱門話題識別'
            ]
        }
    
    def get_or_create_user(self, user_id: str = None) -> str:
        """獲取或創建用戶"""
        if not user_id:
            user_id = str(uuid.uuid4())
        
        user = self.data_manager.get_user(user_id)
        if not user:
            user = self.data_manager.create_user(user_id)
        
        # 更新活動時間
        self.data_manager.update_user_activity(user_id)
        
        return user_id
    
    def process_message(self, message: str, user_id: str = None, session_id: str = None) -> Dict[str, Any]:
        """處理用戶訊息"""
        try:
            # 獲取或創建用戶
            user_id = self.get_or_create_user(user_id)
            
            # 檢查用戶限制
            limit_check = self.data_manager.check_user_limits(user_id)
            if not limit_check['allowed']:
                return {
                    'success': False,
                    'error': limit_check['reason'],
                    'limit_info': limit_check
                }
            
            # 內容過濾
            filter_result = self.content_filter.filter_message(message)
            if not filter_result['allowed']:
                return {
                    'success': False,
                    'error': filter_result['reason'],
                    'suggestions': filter_result.get('suggestions', [])
                }
            
            # 獲取或創建會話
            if not session_id:
                session = self.data_manager.create_session(user_id)
                session_id = session.session_id
            else:
                session = self.data_manager.get_session(session_id)
                if not session:
                    session = self.data_manager.create_session(user_id)
                    session_id = session.session_id
            
            # 創建用戶訊息
            user_message = self._create_message(user_id, 'user', message, filter_result['category'])
            self.data_manager.add_message_to_session(session_id, user_message)
            
            # 生成AI回應
            ai_response = self._generate_ai_response(message, filter_result, user_id, session_id)
            
            # 創建AI訊息
            ai_message = self._create_message(user_id, 'assistant', ai_response['content'], ai_response['category'])
            self.data_manager.add_message_to_session(session_id, ai_message)
            
            # 增加聊天次數
            self.data_manager.increment_chat_count(user_id)
            
            return {
                'success': True,
                'content': ai_response['content'],
                'category': ai_response['category'],
                'session_id': session_id,
                'user_id': user_id,
                'usage_info': {
                    'daily_remaining': limit_check['daily_remaining'],
                    'monthly_remaining': limit_check['monthly_remaining'],
                    'subscription_level': limit_check['subscription_level']
                }
            }
            
        except Exception as e:
            logger.error(f"處理訊息失敗: {e}")
            return {
                'success': False,
                'error': '處理您的請求時發生錯誤，請稍後再試。'
            }
    
    def _create_message(self, user_id: str, message_type: str, content: str, category: str) -> Any:
        """創建訊息對象"""
        from .models.ai_assistant import ChatMessage
        
        message = ChatMessage()
        message.user_id = user_id
        message.message_type = message_type
        message.content = content
        message.category = category
        message.tokens_used = len(content.split())  # 簡單的token計算
        message.api_cost = 0.0  # 可以根據實際API成本計算
        
        return message
    
    def _generate_ai_response(self, user_message: str, filter_result: Dict[str, Any], user_id: str, session_id: str) -> Dict[str, Any]:
        """生成AI回應"""
        try:
            # 根據問題類別生成不同的回應
            category = filter_result['category']
            
            if category == 'wordcloud':
                return self._handle_wordcloud_question(user_message)
            elif category == 'emotion':
                return self._handle_emotion_question(user_message)
            elif category == 'volume':
                return self._handle_volume_question(user_message)
            elif category == 'trend':
                return self._handle_trend_question(user_message)
            elif category == 'platform':
                return self._handle_platform_question(user_message)
            elif category == 'guide':
                return self._handle_guide_question(user_message)
            elif category == 'politician':
                return self._handle_politician_question(user_message)
            else:
                return self._handle_general_question(user_message)
                
        except Exception as e:
            logger.error(f"生成AI回應失敗: {e}")
            return {
                'content': '抱歉，我暫時無法回答這個問題。請稍後再試。',
                'category': 'error'
            }
    
    def _handle_wordcloud_question(self, message: str) -> Dict[str, Any]:
        """處理文字雲相關問題"""
        response = """📊 **文字雲功能說明**

文字雲是我們網站的核心功能之一，它能幫助您了解：

🔍 **功能特色：**
- 顯示立委討論中的熱門關鍵詞
- 字體大小代表討論頻率
- 顏色代表情感傾向（紅色=負面，綠色=正面，藍色=中性）

💡 **如何使用：**
1. 進入立委詳細頁面
2. 查看「文字雲」區塊
3. 點擊關鍵詞可查看相關討論

🎯 **常見關鍵詞含義：**
- 「金句」：網友認同的言論
- 「落跑」：批評逃避責任
- 「好暖」：正面評價
- 「背信」：負面評價

需要我為您解釋特定關鍵詞的含義嗎？"""
        
        return {
            'content': response,
            'category': 'wordcloud'
        }
    
    def _handle_emotion_question(self, message: str) -> Dict[str, Any]:
        """處理情緒分析相關問題"""
        response = """😊 **情緒分析功能**

我們的情緒分析系統能夠：

📈 **分析維度：**
- 憤怒 (Anger)：對立委的不滿情緒
- 悲傷 (Sadness)：失望、難過的情緒
- 高興 (Joy)：支持、認同的情緒
- 恐懼 (Fear)：擔憂、不安的情緒
- 驚訝 (Surprise)：意外、震驚的情緒

📊 **數據來源：**
- PTT 政治版討論
- YouTube 政治影片評論
- Threads 政治討論

🔍 **如何解讀：**
- 情緒分布圖顯示各情緒的佔比
- 時間軸顯示情緒變化趨勢
- 可比較不同立委的情緒反應

想了解特定立委的情緒分析嗎？"""
        
        return {
            'content': response,
            'category': 'emotion'
        }
    
    def _handle_volume_question(self, message: str) -> Dict[str, Any]:
        """處理聲量相關問題"""
        response = """📢 **聲量分析說明**

聲量代表立委在社群平台的討論熱度：

📊 **計算方式：**
- 討論文章數量
- 評論回覆數量
- 分享轉發次數
- 按讚數等互動數據

📈 **聲量指標：**
- 總聲量：所有討論的總和
- 日聲量：每日討論熱度
- 週聲量：每週討論趨勢
- 月聲量：每月討論變化

🔍 **平台比較：**
- PTT：深度討論，意見領袖影響大
- YouTube：視覺化內容，影響力廣
- Threads：即時互動，年輕族群多

需要查看特定立委的聲量數據嗎？"""
        
        return {
            'content': response,
            'category': 'volume'
        }
    
    def _handle_trend_question(self, message: str) -> Dict[str, Any]:
        """處理趨勢相關問題"""
        response = """📈 **趨勢分析功能**

我們的趨勢分析能幫助您了解：

🕐 **時間維度：**
- 日趨勢：每日變化
- 週趨勢：每週變化
- 月趨勢：每月變化
- 年趨勢：年度變化

📊 **分析指標：**
- 聲量趨勢：討論熱度變化
- 情緒趨勢：情感傾向變化
- 關鍵詞趨勢：熱門話題演變
- 平台趨勢：不同平台熱度比較

🎯 **應用場景：**
- 觀察立委聲量變化
- 分析事件影響力
- 預測討論熱度
- 比較不同時期表現

想查看特定時間段的趨勢分析嗎？"""
        
        return {
            'content': response,
            'category': 'trend'
        }
    
    def _handle_platform_question(self, message: str) -> Dict[str, Any]:
        """處理平台相關問題"""
        response = """🌐 **多平台數據整合**

我們整合了三大主要平台：

📱 **PTT 政治版**
- 特色：深度討論、意見領袖影響大
- 用戶：政治關注者、意見領袖
- 內容：政策討論、政治評論

🎬 **YouTube 政治影片**
- 特色：視覺化內容、影響力廣
- 用戶：一般大眾、年輕族群
- 內容：政論節目、記者會、直播

📝 **Threads 政治討論**
- 特色：即時互動、年輕族群多
- 用戶：年輕選民、網路世代
- 內容：即時評論、熱門話題

🔄 **數據整合優勢：**
- 全面性：涵蓋不同用戶群體
- 即時性：反映最新討論趨勢
- 準確性：多平台交叉驗證

想了解特定平台的分析結果嗎？"""
        
        return {
            'content': response,
            'category': 'platform'
        }
    
    def _handle_guide_question(self, message: str) -> Dict[str, Any]:
        """處理使用指南問題"""
        response = """🗺️ **網站使用指南**

歡迎使用 Legislative Recall 立委罷免數據分析平台！

🎯 **主要功能：**

1. **立委檔案** 📋
   - 點擊立委姓名查看詳細資料
   - 包含基本資訊、討論數據、情緒分析

2. **文字雲分析** ☁️
   - 顯示熱門關鍵詞
   - 點擊關鍵詞查看相關討論

3. **情緒分析** 😊
   - 查看情感分布圖表
   - 了解公眾情感傾向

4. **聲量趨勢** 📈
   - 觀察討論熱度變化
   - 比較不同時期表現

5. **平台比較** 🔄
   - 比較PTT、YouTube、Threads數據
   - 了解不同平台特點

💡 **使用技巧：**
- 善用篩選功能
- 觀察時間軸變化
- 比較不同立委數據
- 關注關鍵詞演變

有任何具體功能需要說明嗎？"""
        
        return {
            'content': response,
            'category': 'guide'
        }
    
    def _handle_politician_question(self, message: str) -> Dict[str, Any]:
        """處理立委相關問題"""
        # 提取立委姓名
        legislator_name = self.content_filter.extract_legislator_name(message)
        
        if legislator_name:
            # 搜尋立委相關資訊
            search_results = self.search_integration.search_legislator_news(legislator_name)
            
            response = f"""👤 **{legislator_name} 立委資訊**

📊 **在我們的平台中，您可以查看：**
- 文字雲分析：了解討論熱點
- 情緒分析：查看公眾情感傾向
- 聲量趨勢：觀察討論熱度變化
- 平台比較：PTT、YouTube、Threads數據

🔍 **最新相關資訊：**
"""
            
            if search_results:
                for i, result in enumerate(search_results[:3], 1):
                    response += f"{i}. {result.get('title', '無標題')}\n"
                    response += f"   來源: {result.get('source', '未知')}\n\n"
            else:
                response += "目前沒有找到最新相關資訊。\n\n"
            
            response += f"💡 **建議：**\n點擊 {legislator_name} 的檔案頁面查看詳細數據分析。"
            
        else:
            response = """👥 **立委數據查詢**

我們收錄了多位立委的數據，包括：

📋 **立委列表：**
高虹安、牛煦庭、王鴻薇、江啟臣、賴士葆、蔡適應、劉建國、歐陽立委、黃仁、黃國書、黃建豪、楊瓊瓔、萬美玲、葉元之、廖先翔、賴惠員、鄭正鈐、魯明哲、顏寬恒、羅廷瑋、羅明才、羅智強、謝衣鳳、丁學忠、呂玉玲、李彥秀、林沛祥、林思銘、林德福、邱若華、邱鎮軍、洪孟楷、徐巧芯、徐欣瑩、馬文君、張其祿、張嘉郡、梁文傑、莊瑞雄、陳玉珍、陳建仁、陳昭姿、陳椒華、陳雪生、陳學聖、曾銘宗、游毓蘭、蔡培慧、廖偉翔

💡 **查詢方式：**
- 直接點擊立委姓名
- 使用搜尋功能
- 在首頁瀏覽所有立委

想了解哪位立委的數據呢？"""
        
        return {
            'content': response,
            'category': 'politician'
        }
    
    def _handle_general_question(self, message: str) -> Dict[str, Any]:
        """處理一般問題"""
        response = """🤖 **AI助手功能**

我是您的專屬網站助手，可以幫助您：

📊 **數據分析：**
- 解釋文字雲含義
- 分析情緒趨勢
- 比較聲量數據
- 說明平台差異

🔍 **資訊查詢：**
- 立委背景資訊
- 最新相關新聞
- 熱門討論話題
- 政策影響分析

💡 **使用指南：**
- 網站功能說明
- 操作技巧指導
- 數據解讀幫助

🎯 **特色功能：**
- 點擊文字雲關鍵詞獲取詳細解釋
- 整合外部搜尋結果
- 提供個性化建議

請告訴我您想了解什麼？"""
        
        return {
            'content': response,
            'category': 'general'
        }
    
    def get_user_stats(self, user_id: str) -> Dict[str, Any]:
        """獲取用戶統計"""
        return self.data_manager.get_user_stats(user_id)
    
    def get_system_stats(self) -> Dict[str, Any]:
        """獲取系統統計"""
        return self.data_manager.get_system_stats()

# 創建服務實例
web_ai_service = WebAiAssistant()

@web_ai_bp.route('/chat', methods=['POST'])
def chat():
    """Web AI 助手聊天端點"""
    try:
        data = request.get_json() or {}
        message = data.get('message', '').strip()
        user_id = data.get('user_id')
        session_id = data.get('session_id')
        
        if not message:
            return jsonify({
                'success': False,
                'error': '訊息不能為空'
            }), 400
        
        # 處理訊息
        result = web_ai_service.process_message(message, user_id, session_id)
        
        return jsonify(result)
        
    except Exception as e:
        logger.error(f"Web AI 聊天處理失敗: {e}")
        return jsonify({
            'success': False,
            'error': str(e),
            'content': '抱歉，處理您的請求時發生錯誤。'
        }), 500

@web_ai_bp.route('/user/stats', methods=['GET'])
def get_user_stats():
    """獲取用戶統計"""
    try:
        user_id = request.args.get('user_id')
        if not user_id:
            return jsonify({
                'success': False,
                'error': '缺少用戶ID'
            }), 400
        
        stats = web_ai_service.get_user_stats(user_id)
        return jsonify({
            'success': True,
            'stats': stats
        })
        
    except Exception as e:
        logger.error(f"獲取用戶統計失敗: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@web_ai_bp.route('/system/stats', methods=['GET'])
def get_system_stats():
    """獲取系統統計"""
    try:
        stats = web_ai_service.get_system_stats()
        return jsonify({
            'success': True,
            'stats': stats
        })
        
    except Exception as e:
        logger.error(f"獲取系統統計失敗: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@web_ai_bp.route('/subscription/plans', methods=['GET'])
def get_subscription_plans():
    """獲取訂閱方案列表"""
    try:
        plans = web_ai_service.payment_service.get_subscription_plans()
        return jsonify({
            'success': True,
            'plans': plans
        })
        
    except Exception as e:
        logger.error(f"獲取訂閱方案失敗: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@web_ai_bp.route('/subscription/payment-methods', methods=['GET'])
def get_payment_methods():
    """獲取支付方式列表"""
    try:
        methods = web_ai_service.payment_service.get_payment_methods()
        return jsonify({
            'success': True,
            'methods': methods
        })
        
    except Exception as e:
        logger.error(f"獲取支付方式失敗: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@web_ai_bp.route('/subscription/create-order', methods=['POST'])
def create_payment_order():
    """創建支付訂單"""
    try:
        data = request.get_json() or {}
        user_id = data.get('user_id')
        plan_id = data.get('plan_id')
        payment_method = data.get('payment_method')
        
        if not all([user_id, plan_id, payment_method]):
            return jsonify({
                'success': False,
                'error': '缺少必要參數'
            }), 400
        
        result = web_ai_service.payment_service.create_payment_order(user_id, plan_id, payment_method)
        return jsonify(result)
        
    except Exception as e:
        logger.error(f"創建支付訂單失敗: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@web_ai_bp.route('/subscription/process-payment', methods=['POST'])
def process_payment():
    """處理支付"""
    try:
        data = request.get_json() or {}
        order_id = data.get('order_id')
        payment_data = data.get('payment_data', {})
        
        if not order_id:
            return jsonify({
                'success': False,
                'error': '缺少訂單ID'
            }), 400
        
        result = web_ai_service.payment_service.process_payment(order_id, payment_data)
        return jsonify(result)
        
    except Exception as e:
        logger.error(f"處理支付失敗: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@web_ai_bp.route('/subscription/history', methods=['GET'])
def get_payment_history():
    """獲取支付歷史"""
    try:
        user_id = request.args.get('user_id')
        if not user_id:
            return jsonify({
                'success': False,
                'error': '缺少用戶ID'
            }), 400
        
        history = web_ai_service.payment_service.get_payment_history(user_id)
        return jsonify({
            'success': True,
            'history': history
        })
        
    except Exception as e:
        logger.error(f"獲取支付歷史失敗: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@web_ai_bp.route('/subscription/status', methods=['GET'])
def get_subscription_status():
    """獲取訂閱狀態"""
    try:
        user_id = request.args.get('user_id')
        if not user_id:
            return jsonify({
                'success': False,
                'error': '缺少用戶ID'
            }), 400
        
        result = web_ai_service.payment_service.get_subscription_status(user_id)
        return jsonify(result)
        
    except Exception as e:
        logger.error(f"獲取訂閱狀態失敗: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@web_ai_bp.route('/subscription/upgrade', methods=['POST'])
def upgrade_subscription():
    """升級訂閱"""
    try:
        data = request.get_json() or {}
        user_id = data.get('user_id')
        plan_id = data.get('plan_id')
        
        if not all([user_id, plan_id]):
            return jsonify({
                'success': False,
                'error': '缺少必要參數'
            }), 400
        
        result = web_ai_service.payment_service.upgrade_subscription(user_id, plan_id)
        return jsonify(result)
        
    except Exception as e:
        logger.error(f"升級訂閱失敗: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@web_ai_bp.route('/subscription/cancel', methods=['POST'])
def cancel_subscription():
    """取消訂閱"""
    try:
        data = request.get_json() or {}
        user_id = data.get('user_id')
        
        if not user_id:
            return jsonify({
                'success': False,
                'error': '缺少用戶ID'
            }), 400
        
        result = web_ai_service.payment_service.cancel_subscription(user_id)
        return jsonify(result)
        
    except Exception as e:
        logger.error(f"取消訂閱失敗: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500
