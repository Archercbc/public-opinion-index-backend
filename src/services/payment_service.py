"""
付費系統服務
處理訂閱升級、支付流程、訂單管理等
"""

import os
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
import uuid

from ..models.ai_assistant import PaymentRecord, User
from .ai_data_manager import AiDataManager

logger = logging.getLogger(__name__)

class PaymentService:
    """付費系統服務"""
    
    def __init__(self):
        self.data_manager = AiDataManager()
        
        # 訂閱方案配置
        self.subscription_plans = {
            'premium': {
                'name': '進階版',
                'price': 99,
                'currency': 'TWD',
                'duration_days': 30,
                'daily_chats': 50,
                'monthly_chats': 500,
                'features': [
                    '每日 50 次聊天',
                    '每月 500 次聊天',
                    '進階分析功能',
                    '搜尋引擎整合',
                    '優先客服支援'
                ]
            },
            'pro': {
                'name': '專業版',
                'price': 299,
                'currency': 'TWD',
                'duration_days': 30,
                'daily_chats': 200,
                'monthly_chats': 2000,
                'features': [
                    '每日 200 次聊天',
                    '每月 2000 次聊天',
                    '所有進階功能',
                    'API 存取權限',
                    '專屬客服支援',
                    '客製化分析'
                ]
            }
        }
        
        # 支付方式配置
        self.payment_methods = {
            'credit_card': {
                'name': '信用卡',
                'icon': '💳',
                'enabled': True
            },
            'line_pay': {
                'name': 'LINE Pay',
                'icon': '📱',
                'enabled': True
            },
            'bank_transfer': {
                'name': '銀行轉帳',
                'icon': '🏦',
                'enabled': True
            }
        }
    
    def get_subscription_plans(self) -> Dict[str, Any]:
        """獲取訂閱方案列表"""
        return self.subscription_plans
    
    def get_payment_methods(self) -> Dict[str, Any]:
        """獲取支付方式列表"""
        return self.payment_methods
    
    def create_payment_order(self, user_id: str, plan_id: str, payment_method: str) -> Dict[str, Any]:
        """創建支付訂單"""
        try:
            # 檢查用戶是否存在
            user = self.data_manager.get_user(user_id)
            if not user:
                return {
                    'success': False,
                    'error': '用戶不存在'
                }
            
            # 檢查方案是否存在
            if plan_id not in self.subscription_plans:
                return {
                    'success': False,
                    'error': '無效的訂閱方案'
                }
            
            # 檢查支付方式是否可用
            if payment_method not in self.payment_methods:
                return {
                    'success': False,
                    'error': '無效的支付方式'
                }
            
            if not self.payment_methods[payment_method]['enabled']:
                return {
                    'success': False,
                    'error': '該支付方式暫時不可用'
                }
            
            plan = self.subscription_plans[plan_id]
            
            # 創建支付記錄
            payment_record = self.data_manager.create_payment_record(
                user_id=user_id,
                amount=plan['price'],
                subscription_level=plan_id,
                duration_days=plan['duration_days'],
                payment_method=payment_method
            )
            
            # 生成訂單信息
            order_info = {
                'order_id': payment_record.payment_id,
                'user_id': user_id,
                'plan_id': plan_id,
                'plan_name': plan['name'],
                'amount': plan['price'],
                'currency': plan['currency'],
                'payment_method': payment_method,
                'payment_method_name': self.payment_methods[payment_method]['name'],
                'duration_days': plan['duration_days'],
                'features': plan['features'],
                'created_at': payment_record.created_at.isoformat(),
                'expires_at': (payment_record.created_at + timedelta(hours=24)).isoformat()
            }
            
            logger.info(f"創建支付訂單: {order_info['order_id']} for user: {user_id}")
            
            return {
                'success': True,
                'order': order_info
            }
            
        except Exception as e:
            logger.error(f"創建支付訂單失敗: {e}")
            return {
                'success': False,
                'error': '創建訂單失敗，請稍後再試'
            }
    
    def process_payment(self, order_id: str, payment_data: Dict[str, Any]) -> Dict[str, Any]:
        """處理支付"""
        try:
            # 這裡應該整合實際的支付系統
            # 目前使用模擬支付處理
            
            # 模擬支付驗證
            if not self._validate_payment_data(payment_data):
                return {
                    'success': False,
                    'error': '支付信息無效'
                }
            
            # 模擬支付處理
            payment_success = self._simulate_payment_processing(order_id, payment_data)
            
            if payment_success:
                # 完成支付
                self.data_manager.complete_payment(order_id)
                
                logger.info(f"支付成功: {order_id}")
                
                return {
                    'success': True,
                    'message': '支付成功',
                    'order_id': order_id
                }
            else:
                return {
                    'success': False,
                    'error': '支付處理失敗'
                }
                
        except Exception as e:
            logger.error(f"處理支付失敗: {e}")
            return {
                'success': False,
                'error': '支付處理失敗，請稍後再試'
            }
    
    def _validate_payment_data(self, payment_data: Dict[str, Any]) -> bool:
        """驗證支付數據"""
        # 這裡應該根據不同的支付方式進行驗證
        # 目前使用簡單的驗證
        
        required_fields = ['amount', 'currency', 'payment_method']
        
        for field in required_fields:
            if field not in payment_data:
                return False
        
        # 檢查金額
        if not isinstance(payment_data['amount'], (int, float)) or payment_data['amount'] <= 0:
            return False
        
        # 檢查貨幣
        if payment_data['currency'] not in ['TWD', 'USD']:
            return False
        
        # 檢查支付方式
        if payment_data['payment_method'] not in self.payment_methods:
            return False
        
        return True
    
    def _simulate_payment_processing(self, order_id: str, payment_data: Dict[str, Any]) -> bool:
        """模擬支付處理"""
        # 這裡應該調用實際的支付API
        # 目前使用模擬處理
        
        import time
        import random
        
        # 模擬處理時間
        time.sleep(1)
        
        # 模擬成功率（95%）
        success_rate = 0.95
        return random.random() < success_rate
    
    def get_payment_history(self, user_id: str) -> List[Dict[str, Any]]:
        """獲取用戶支付歷史"""
        try:
            # 這裡應該從數據庫獲取支付記錄
            # 目前返回模擬數據
            
            payments_data = self.data_manager._load_json(self.data_manager.payments_file)
            user_payments = []
            
            for payment_data in payments_data:
                if payment_data.get('user_id') == user_id:
                    payment_record = PaymentRecord.from_dict(payment_data)
                    
                    payment_info = {
                        'payment_id': payment_record.payment_id,
                        'amount': payment_record.amount,
                        'currency': payment_record.currency,
                        'subscription_level': payment_record.subscription_level,
                        'payment_method': payment_record.payment_method,
                        'status': payment_record.status,
                        'created_at': payment_record.created_at.isoformat(),
                        'completed_at': payment_record.completed_at.isoformat() if payment_record.completed_at else None
                    }
                    
                    user_payments.append(payment_info)
            
            # 按創建時間排序
            user_payments.sort(key=lambda x: x['created_at'], reverse=True)
            
            return user_payments
            
        except Exception as e:
            logger.error(f"獲取支付歷史失敗: {e}")
            return []
    
    def cancel_subscription(self, user_id: str) -> Dict[str, Any]:
        """取消訂閱"""
        try:
            user = self.data_manager.get_user(user_id)
            if not user:
                return {
                    'success': False,
                    'error': '用戶不存在'
                }
            
            # 檢查是否有有效訂閱
            if user.subscription_level == 'free':
                return {
                    'success': False,
                    'error': '您目前沒有有效訂閱'
                }
            
            if not user.subscription_expires or user.subscription_expires < datetime.now():
                return {
                    'success': False,
                    'error': '您的訂閱已過期'
                }
            
            # 設置訂閱為免費
            user.subscription_level = 'free'
            user.subscription_expires = None
            self.data_manager._save_user(user)
            
            logger.info(f"取消訂閱: user {user_id}")
            
            return {
                'success': True,
                'message': '訂閱已取消，將在當前計費週期結束後生效'
            }
            
        except Exception as e:
            logger.error(f"取消訂閱失敗: {e}")
            return {
                'success': False,
                'error': '取消訂閱失敗，請稍後再試'
            }
    
    def get_subscription_status(self, user_id: str) -> Dict[str, Any]:
        """獲取訂閱狀態"""
        try:
            user = self.data_manager.get_user(user_id)
            if not user:
                return {
                    'success': False,
                    'error': '用戶不存在'
                }
            
            status_info = {
                'subscription_level': user.subscription_level,
                'subscription_name': self.subscription_plans.get(user.subscription_level, {}).get('name', '免費版'),
                'subscription_expires': user.subscription_expires.isoformat() if user.subscription_expires else None,
                'is_active': user.subscription_expires and user.subscription_expires > datetime.now(),
                'days_remaining': None
            }
            
            # 計算剩餘天數
            if user.subscription_expires and user.subscription_expires > datetime.now():
                days_remaining = (user.subscription_expires - datetime.now()).days
                status_info['days_remaining'] = days_remaining
            
            return {
                'success': True,
                'status': status_info
            }
            
        except Exception as e:
            logger.error(f"獲取訂閱狀態失敗: {e}")
            return {
                'success': False,
                'error': '獲取訂閱狀態失敗'
            }
    
    def upgrade_subscription(self, user_id: str, plan_id: str) -> Dict[str, Any]:
        """升級訂閱（簡化版本，直接升級）"""
        try:
            user = self.data_manager.get_user(user_id)
            if not user:
                return {
                    'success': False,
                    'error': '用戶不存在'
                }
            
            if plan_id not in self.subscription_plans:
                return {
                    'success': False,
                    'error': '無效的訂閱方案'
                }
            
            plan = self.subscription_plans[plan_id]
            
            # 更新用戶訂閱
            user.subscription_level = plan_id
            user.subscription_expires = datetime.now() + timedelta(days=plan['duration_days'])
            self.data_manager._save_user(user)
            
            logger.info(f"升級訂閱: user {user_id} -> {plan_id}")
            
            return {
                'success': True,
                'message': f'已成功升級到{plan["name"]}',
                'subscription_level': plan_id,
                'expires_at': user.subscription_expires.isoformat()
            }
            
        except Exception as e:
            logger.error(f"升級訂閱失敗: {e}")
            return {
                'success': False,
                'error': '升級訂閱失敗，請稍後再試'
            } 