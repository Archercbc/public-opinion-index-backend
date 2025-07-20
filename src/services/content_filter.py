"""
內容過濾器
用於阻擋不相關的問題和確保問題與網站功能相關
"""

import re
import logging
from typing import Dict, Any, List, Tuple
from datetime import datetime

logger = logging.getLogger(__name__)

class ContentFilter:
    """內容過濾器"""
    
    def __init__(self):
        # 網站相關關鍵詞
        self.website_keywords = [
            # 立委相關
            '立委', '議員', '政治人物', '政治', '選舉', '罷免', '投票',
            '高虹安', '牛煦庭', '王鴻薇', '江啟臣', '賴士葆', '蔡適應',
            '劉建國', '歐陽立委', '黃仁', '黃國書', '黃建豪', '楊瓊瓔',
            '萬美玲', '葉元之', '廖先翔', '賴惠員', '鄭正鈐', '魯明哲',
            '顏寬恒', '羅廷瑋', '羅明才', '羅智強', '謝衣鳳', '丁學忠',
            '呂玉玲', '李彥秀', '林沛祥', '林思銘', '林德福', '邱若華',
            '邱鎮軍', '洪孟楷', '徐巧芯', '徐欣瑩', '馬文君', '張其祿',
            '張嘉郡', '梁文傑', '莊瑞雄', '陳玉珍', '陳建仁', '陳昭姿',
            '陳椒華', '陳雪生', '陳學聖', '曾銘宗', '游毓蘭', '蔡培慧', '廖偉翔',
            
            # 網站功能
            '文字雲', '情緒分析', '聲量', '輿情', '社群', '討論',
            'PTT', 'YouTube', 'Threads', '評論', '留言', '貼文',
            '數據', '分析', '統計', '趨勢', '熱門', '關鍵詞',
            '網站', '平台', '功能', '使用', '查詢', '搜尋',
            
            # 新聞和事件
            '新聞', '事件', '危機', '爭議', '政策', '法案',
            '社會', '民生', '經濟', '教育', '交通', '環保',
            '醫療', '防疫', '疫苗', '口罩', '隔離', '封城',
            
            # 情感和評價
            '支持', '反對', '滿意', '不滿意', '喜歡', '討厭',
            '憤怒', '悲傷', '高興', '失望', '感動', '溫暖',
            '金句', '落跑', '背信', '好暖', '暖男', '失望',
            
            # 時間相關
            '最近', '今天', '昨天', '這週', '這月', '今年',
            '趨勢', '變化', '上升', '下降', '增加', '減少',
            
            # 通用詞彙
            '如何', '什麼', '為什麼', '怎麼', '哪裡', '何時',
            '誰', '哪個', '哪些', '多少', '幾個', '排名',
            '比較', '分析', '解釋', '說明', '介紹', '幫助'
        ]
        
        # 不相關的關鍵詞（會導致問題被阻擋）
        self.irrelevant_keywords = [
            # 完全無關的話題
            '遊戲', '電影', '音樂', '美食', '旅遊', '購物',
            '化妝品', '時尚', '運動', '健身', '減肥', '美容',
            '星座', '算命', '占卜', '風水', '宗教', '信仰',
            '娛樂', '八卦', '明星', '藝人', '網紅', '直播',
            '股票', '投資', '理財', '保險', '房地產', '買房',
            '汽車', '機車', '改裝', '保養', '維修', '駕照',
            '寵物', '貓', '狗', '鳥', '魚', '飼養', '訓練',
            '植物', '園藝', '種植', '盆栽', '花卉', '多肉',
            '手工藝', 'DIY', '編織', '繪畫', '攝影', '設計',
            '程式', '軟體', '硬體', '網路', '手機', '電腦',
            '數學', '物理', '化學', '生物', '歷史', '地理',
            '文學', '小說', '詩歌', '散文', '翻譯', '語言',
            '醫學', '疾病', '症狀', '治療', '藥物', '手術',
            '法律', '訴訟', '合約', '專利', '商標', '版權'
        ]
        
        # 惡意或垃圾內容
        self.spam_keywords = [
            '賭博', '博彩', '六合彩', '大樂透', '刮刮樂',
            '色情', '成人', '約炮', '一夜情', '援交',
            '毒品', '大麻', '搖頭丸', '安非他命', '海洛因',
            '詐騙', '中獎', '獎金', '免費', '賺錢', '致富',
            '黑客', '破解', '盜版', '破解版', '免費版',
            '病毒', '木馬', '後門', '漏洞', '攻擊'
        ]
        
        # 網站功能相關的問題模式
        self.website_patterns = [
            r'(立委|議員|政治人物).*(分析|數據|聲量|輿情)',
            r'(文字雲|情緒分析).*(什麼|如何|怎麼)',
            r'(PTT|YouTube|Threads).*(討論|評論|留言)',
            r'(網站|平台).*(功能|使用|操作)',
            r'(數據|統計|趨勢).*(分析|查詢|搜尋)',
            r'(最近|今天|這週).*(熱門|討論|爭議)',
            r'(誰|哪個).*(最|比較|排名)',
            r'(如何|怎麼).*(使用|查詢|分析)',
            r'(介紹|說明).*(功能|特色|用途)',
            r'(幫助|協助).*(使用|操作|查詢)'
        ]
        
        # 編譯正則表達式
        self.website_regex = [re.compile(pattern, re.IGNORECASE) for pattern in self.website_patterns]
    
    def filter_message(self, message: str) -> Dict[str, Any]:
        """
        過濾訊息內容
        
        Returns:
            Dict with keys:
            - allowed: bool - 是否允許
            - reason: str - 阻擋原因（如果被阻擋）
            - category: str - 問題類別
            - confidence: float - 相關性信心度
        """
        message_lower = message.lower().strip()
        
        # 檢查是否為空或太短
        if len(message_lower) < 3:
            return {
                'allowed': False,
                'reason': '訊息太短，請輸入更詳細的問題',
                'category': 'too_short',
                'confidence': 0.0
            }
        
        # 檢查垃圾內容
        if self._contains_spam(message_lower):
            return {
                'allowed': False,
                'reason': '訊息包含不當內容，請重新輸入',
                'category': 'spam',
                'confidence': 0.0
            }
        
        # 檢查是否包含網站相關關鍵詞
        website_score = self._calculate_website_relevance(message_lower)
        
        # 檢查是否包含不相關關鍵詞
        irrelevant_score = self._calculate_irrelevance(message_lower)
        
        # 檢查是否匹配網站功能模式
        pattern_score = self._calculate_pattern_match(message_lower)
        
        # 計算總體相關性分數
        total_score = website_score + pattern_score - irrelevant_score
        
        # 判斷是否允許
        if total_score >= 0.3:  # 相關性閾值
            category = self._determine_category(message_lower)
            return {
                'allowed': True,
                'category': category,
                'confidence': min(total_score, 1.0),
                'keywords_found': self._extract_keywords(message_lower)
            }
        else:
            return {
                'allowed': False,
                'reason': '問題與網站功能無關，請詢問關於立委數據分析、文字雲、情緒分析等相關問題',
                'category': 'irrelevant',
                'confidence': total_score,
                'suggestions': self._get_suggestions()
            }
    
    def _contains_spam(self, message: str) -> bool:
        """檢查是否包含垃圾內容"""
        for keyword in self.spam_keywords:
            if keyword in message:
                return True
        return False
    
    def _calculate_website_relevance(self, message: str) -> float:
        """計算與網站相關性分數"""
        score = 0.0
        found_keywords = []
        
        for keyword in self.website_keywords:
            if keyword in message:
                score += 0.1
                found_keywords.append(keyword)
        
        # 根據找到的關鍵詞數量調整分數
        if len(found_keywords) >= 3:
            score += 0.2
        elif len(found_keywords) >= 2:
            score += 0.1
        
        return min(score, 1.0)
    
    def _calculate_irrelevance(self, message: str) -> float:
        """計算不相關性分數"""
        score = 0.0
        
        for keyword in self.irrelevant_keywords:
            if keyword in message:
                score += 0.2  # 不相關關鍵詞的懲罰分數
        
        return min(score, 1.0)
    
    def _calculate_pattern_match(self, message: str) -> float:
        """計算模式匹配分數"""
        score = 0.0
        
        for regex in self.website_regex:
            if regex.search(message):
                score += 0.3  # 模式匹配的獎勵分數
        
        return min(score, 1.0)
    
    def _determine_category(self, message: str) -> str:
        """確定問題類別"""
        if any(word in message for word in ['文字雲', '關鍵詞', '熱門']):
            return 'wordcloud'
        elif any(word in message for word in ['情緒', '情感', '憤怒', '悲傷', '高興']):
            return 'emotion'
        elif any(word in message for word in ['聲量', '討論', '輿情', '熱度']):
            return 'volume'
        elif any(word in message for word in ['趨勢', '變化', '上升', '下降']):
            return 'trend'
        elif any(word in message for word in ['PTT', 'YouTube', 'Threads']):
            return 'platform'
        elif any(word in message for word in ['功能', '使用', '操作', '幫助']):
            return 'guide'
        elif any(word in message for word in ['立委', '議員', '政治人物']):
            return 'politician'
        else:
            return 'general'
    
    def _extract_keywords(self, message: str) -> List[str]:
        """提取找到的關鍵詞"""
        found_keywords = []
        for keyword in self.website_keywords:
            if keyword in message:
                found_keywords.append(keyword)
        return found_keywords
    
    def _get_suggestions(self) -> List[str]:
        """獲取建議問題"""
        return [
            "這個網站有哪些功能？",
            "如何查看立委的文字雲分析？",
            "如何分析立委的情緒趨勢？",
            "PTT和YouTube的討論有什麼不同？",
            "誰是最受討論的立委？",
            "如何查詢特定立委的數據？",
            "文字雲中的關鍵詞代表什麼？",
            "如何比較不同立委的聲量？"
        ]
    
    def is_legislator_related(self, message: str) -> bool:
        """檢查是否與立委相關"""
        legislator_names = [
            '高虹安', '牛煦庭', '王鴻薇', '江啟臣', '賴士葆', '蔡適應',
            '劉建國', '歐陽立委', '黃仁', '黃國書', '黃建豪', '楊瓊瓔',
            '萬美玲', '葉元之', '廖先翔', '賴惠員', '鄭正鈐', '魯明哲',
            '顏寬恒', '羅廷瑋', '羅明才', '羅智強', '謝衣鳳', '丁學忠',
            '呂玉玲', '李彥秀', '林沛祥', '林思銘', '林德福', '邱若華',
            '邱鎮軍', '洪孟楷', '徐巧芯', '徐欣瑩', '馬文君', '張其祿',
            '張嘉郡', '梁文傑', '莊瑞雄', '陳玉珍', '陳建仁', '陳昭姿',
            '陳椒華', '陳雪生', '陳學聖', '曾銘宗', '游毓蘭', '蔡培慧', '廖偉翔'
        ]
        
        message_lower = message.lower()
        return any(name in message_lower for name in legislator_names)
    
    def extract_legislator_name(self, message: str) -> str:
        """提取立委姓名"""
        legislator_names = [
            '高虹安', '牛煦庭', '王鴻薇', '江啟臣', '賴士葆', '蔡適應',
            '劉建國', '歐陽立委', '黃仁', '黃國書', '黃建豪', '楊瓊瓔',
            '萬美玲', '葉元之', '廖先翔', '賴惠員', '鄭正鈐', '魯明哲',
            '顏寬恒', '羅廷瑋', '羅明才', '羅智強', '謝衣鳳', '丁學忠',
            '呂玉玲', '李彥秀', '林沛祥', '林思銘', '林德福', '邱若華',
            '邱鎮軍', '洪孟楷', '徐巧芯', '徐欣瑩', '馬文君', '張其祿',
            '張嘉郡', '梁文傑', '莊瑞雄', '陳玉珍', '陳建仁', '陳昭姿',
            '陳椒華', '陳雪生', '陳學聖', '曾銘宗', '游毓蘭', '蔡培慧', '廖偉翔'
        ]
        
        for name in legislator_names:
            if name in message:
                return name
        
        return "" 