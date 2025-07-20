"""
AI 助手數據存儲管理器
處理用戶數據、聊天記錄、使用統計等的存儲和檢索
"""

import os
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
from pathlib import Path

from ..models.ai_assistant import User, ChatMessage, ChatSession, PaymentRecord, UsageLimit

logger = logging.getLogger(__name__)

class AiDataManager:
    """AI 助手數據管理器"""
    
    def __init__(self, data_dir: str = "ai_assistant_data"):
        self.data_dir = Path(data_dir)
        self.users_file = self.data_dir / "users.json"
        self.sessions_file = self.data_dir / "sessions.json"
        self.payments_file = self.data_dir / "payments.json"
        self.stats_file = self.data_dir / "stats.json"
        
        # 確保目錄存在
        self.data_dir.mkdir(exist_ok=True)
        
        # 初始化文件
        self._init_files()
        
        # 內存緩存
        self._users_cache: Dict[str, User] = {}
        self._sessions_cache: Dict[str, ChatSession] = {}
        self._payments_cache: Dict[str, PaymentRecord] = {}
        
    def _init_files(self):
        """初始化數據文件"""
        files = [
            (self.users_file, []),
            (self.sessions_file, []),
            (self.payments_file, []),
            (self.stats_file, {})
        ]
        
        for file_path, default_data in files:
            if not file_path.exists():
                with open(file_path, 'w', encoding='utf-8') as f:
                    json.dump(default_data, f, ensure_ascii=False, indent=2)
                logger.info(f"創建數據文件: {file_path}")
    
    def _load_json(self, file_path: Path) -> Any:
        """加載JSON文件"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"加載文件失敗 {file_path}: {e}")
            return []
    
    def _save_json(self, file_path: Path, data: Any):
        """保存JSON文件"""
        try:
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存文件失敗 {file_path}: {e}")
    
    # 用戶管理
    def get_user(self, user_id: str) -> Optional[User]:
        """獲取用戶"""
        if user_id in self._users_cache:
            return self._users_cache[user_id]
        
        users_data = self._load_json(self.users_file)
        for user_data in users_data:
            if user_data.get('user_id') == user_id:
                user = User.from_dict(user_data)
                self._users_cache[user_id] = user
                return user
        return None
    
    def create_user(self, user_id: str = None) -> User:
        """創建新用戶"""
        user = User(user_id)
        self._users_cache[user.user_id] = user
        self._save_user(user)
        logger.info(f"創建新用戶: {user.user_id}")
        return user
    
    def _save_user(self, user: User):
        """保存用戶數據"""
        users_data = self._load_json(self.users_file)
        
        # 查找並更新或添加用戶
        found = False
        for i, user_data in enumerate(users_data):
            if user_data.get('user_id') == user.user_id:
                users_data[i] = user.to_dict()
                found = True
                break
        
        if not found:
            users_data.append(user.to_dict())
        
        self._save_json(self.users_file, users_data)
    
    def update_user_activity(self, user_id: str):
        """更新用戶活動時間"""
        user = self.get_user(user_id)
        if user:
            user.last_active = datetime.now()
            self._save_user(user)
    
    def reset_user_counters(self, user_id: str):
        """重置用戶計數器"""
        user = self.get_user(user_id)
        if user:
            today = datetime.now().date()
            if user.last_reset_date < today:
                user.daily_chat_count = 0
                user.last_reset_date = today
                
                # 檢查是否需要重置月度計數
                if today.month != user.last_reset_date.month:
                    user.monthly_chat_count = 0
                
                self._save_user(user)
                logger.info(f"重置用戶計數器: {user_id}")
    
    def increment_chat_count(self, user_id: str):
        """增加聊天次數"""
        user = self.get_user(user_id)
        if user:
            user.daily_chat_count += 1
            user.monthly_chat_count += 1
            user.total_chat_count += 1
            self._save_user(user)
    
    def check_user_limits(self, user_id: str) -> Dict[str, Any]:
        """檢查用戶使用限制"""
        user = self.get_user(user_id)
        if not user:
            return {'allowed': False, 'reason': '用戶不存在'}
        
        # 重置計數器
        self.reset_user_counters(user_id)
        
        # 檢查訂閱狀態
        if user.subscription_expires and user.subscription_expires < datetime.now():
            user.subscription_level = 'free'
            user.subscription_expires = None
            self._save_user(user)
        
        limits = UsageLimit.get_limits(user.subscription_level)
        
        # 檢查每日限制
        if user.daily_chat_count >= limits['daily_chats']:
            return {
                'allowed': False,
                'reason': f'已達到每日聊天限制 ({limits["daily_chats"]}次)',
                'limit_type': 'daily',
                'current': user.daily_chat_count,
                'limit': limits['daily_chats']
            }
        
        # 檢查月度限制
        if user.monthly_chat_count >= limits['monthly_chats']:
            return {
                'allowed': False,
                'reason': f'已達到月度聊天限制 ({limits["monthly_chats"]}次)',
                'limit_type': 'monthly',
                'current': user.monthly_chat_count,
                'limit': limits['monthly_chats']
            }
        
        return {
            'allowed': True,
            'subscription_level': user.subscription_level,
            'daily_remaining': limits['daily_chats'] - user.daily_chat_count,
            'monthly_remaining': limits['monthly_chats'] - user.monthly_chat_count,
            'limits': limits
        }
    
    # 聊天會話管理
    def get_session(self, session_id: str) -> Optional[ChatSession]:
        """獲取聊天會話"""
        if session_id in self._sessions_cache:
            return self._sessions_cache[session_id]
        
        sessions_data = self._load_json(self.sessions_file)
        for session_data in sessions_data:
            if session_data.get('session_id') == session_id:
                session = ChatSession.from_dict(session_data)
                self._sessions_cache[session_id] = session
                return session
        return None
    
    def create_session(self, user_id: str) -> ChatSession:
        """創建新聊天會話"""
        session = ChatSession()
        session.user_id = user_id
        self._sessions_cache[session.session_id] = session
        self._save_session(session)
        logger.info(f"創建新會話: {session.session_id} for user: {user_id}")
        return session
    
    def _save_session(self, session: ChatSession):
        """保存會話數據"""
        sessions_data = self._load_json(self.sessions_file)
        
        # 查找並更新或添加會話
        found = False
        for i, session_data in enumerate(sessions_data):
            if session_data.get('session_id') == session.session_id:
                sessions_data[i] = session.to_dict()
                found = True
                break
        
        if not found:
            sessions_data.append(session.to_dict())
        
        self._save_json(self.sessions_file, sessions_data)
    
    def add_message_to_session(self, session_id: str, message: ChatMessage):
        """向會話添加訊息"""
        session = self.get_session(session_id)
        if session:
            session.add_message(message)
            self._save_session(session)
    
    def get_user_sessions(self, user_id: str, limit: int = 10) -> List[ChatSession]:
        """獲取用戶的會話列表"""
        sessions_data = self._load_json(self.sessions_file)
        user_sessions = []
        
        for session_data in sessions_data:
            if session_data.get('user_id') == user_id:
                session = ChatSession.from_dict(session_data)
                user_sessions.append(session)
        
        # 按最後活動時間排序
        user_sessions.sort(key=lambda x: x.last_activity, reverse=True)
        return user_sessions[:limit]
    
    # 付費記錄管理
    def create_payment_record(self, user_id: str, amount: float, subscription_level: str, 
                            duration_days: int, payment_method: str) -> PaymentRecord:
        """創建付費記錄"""
        record = PaymentRecord()
        record.user_id = user_id
        record.amount = amount
        record.subscription_level = subscription_level
        record.duration_days = duration_days
        record.payment_method = payment_method
        
        self._payments_cache[record.payment_id] = record
        self._save_payment_record(record)
        logger.info(f"創建付費記錄: {record.payment_id} for user: {user_id}")
        return record
    
    def _save_payment_record(self, record: PaymentRecord):
        """保存付費記錄"""
        payments_data = self._load_json(self.payments_file)
        
        # 查找並更新或添加記錄
        found = False
        for i, payment_data in enumerate(payments_data):
            if payment_data.get('payment_id') == record.payment_id:
                payments_data[i] = record.to_dict()
                found = True
                break
        
        if not found:
            payments_data.append(record.to_dict())
        
        self._save_json(self.payments_file, payments_data)
    
    def complete_payment(self, payment_id: str):
        """完成付費"""
        payments_data = self._load_json(self.payments_file)
        
        for payment_data in payments_data:
            if payment_data.get('payment_id') == payment_id:
                payment_data['status'] = 'completed'
                payment_data['completed_at'] = datetime.now().isoformat()
                
                # 更新用戶訂閱
                user_id = payment_data['user_id']
                user = self.get_user(user_id)
                if user:
                    user.subscription_level = payment_data['subscription_level']
                    user.subscription_expires = datetime.now() + timedelta(days=payment_data['duration_days'])
                    self._save_user(user)
                
                self._save_json(self.payments_file, payments_data)
                logger.info(f"完成付費: {payment_id}")
                break
    
    # 統計數據
    def get_user_stats(self, user_id: str) -> Dict[str, Any]:
        """獲取用戶統計數據"""
        user = self.get_user(user_id)
        if not user:
            return {}
        
        sessions = self.get_user_sessions(user_id)
        total_sessions = len(sessions)
        total_messages = sum(len(session.messages) for session in sessions)
        total_tokens = sum(session.total_tokens for session in sessions)
        total_cost = sum(session.total_cost for session in sessions)
        
        return {
            'user_id': user_id,
            'subscription_level': user.subscription_level,
            'subscription_expires': user.subscription_expires.isoformat() if user.subscription_expires else None,
            'total_chat_count': user.total_chat_count,
            'daily_chat_count': user.daily_chat_count,
            'monthly_chat_count': user.monthly_chat_count,
            'total_sessions': total_sessions,
            'total_messages': total_messages,
            'total_tokens': total_tokens,
            'total_cost': total_cost,
            'created_at': user.created_at.isoformat(),
            'last_active': user.last_active.isoformat()
        }
    
    def get_system_stats(self) -> Dict[str, Any]:
        """獲取系統統計數據"""
        users_data = self._load_json(self.users_file)
        sessions_data = self._load_json(self.sessions_file)
        payments_data = self._load_json(self.payments_file)
        
        total_users = len(users_data)
        total_sessions = len(sessions_data)
        total_payments = len(payments_data)
        
        # 計算活躍用戶
        active_users = 0
        for user_data in users_data:
            last_active = datetime.fromisoformat(user_data['last_active'])
            if (datetime.now() - last_active).days <= 7:
                active_users += 1
        
        # 計算收入
        total_revenue = sum(
            payment['amount'] for payment in payments_data 
            if payment['status'] == 'completed'
        )
        
        return {
            'total_users': total_users,
            'active_users': active_users,
            'total_sessions': total_sessions,
            'total_payments': total_payments,
            'total_revenue': total_revenue
        } 