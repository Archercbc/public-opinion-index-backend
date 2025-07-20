#!/usr/bin/env python3
"""
修復 final_data 中缺少的日期信息
從 alldata 中提取日期，對照相同用戶，取最後日期更新到 final_data
"""

import os
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional
import re

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class DateFixer:
    """日期修復器"""
    
    def __init__(self):
        self.alldata_dir = "crawler/processed/alldata"
        self.final_data_dir = "crawler/processed/final_data"
        
    def convert_relative_time_to_date(self, relative_time: str) -> Optional[datetime]:
        """將相對時間轉換為絕對日期"""
        try:
            if not relative_time:
                return None
                
            current_time = datetime.now()
            
            # 移除多餘的文本
            relative_time = relative_time.replace("(已編輯)", "").strip()
            
            # 首先檢查是否為絕對日期格式
            absolute_date_patterns = [
                # YYYY/MM/DD HH:MM
                r'(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{1,2})',
                # YYYY-MM-DD HH:MM
                r'(\d{4})-(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{1,2})',
                # YYYY.MM.DD HH:MM
                r'(\d{4})\.(\d{1,2})\.(\d{1,2})\s+(\d{1,2}):(\d{1,2})',
                # YYYY/MM/DD
                r'(\d{4})/(\d{1,2})/(\d{1,2})',
                # YYYY-MM-DD
                r'(\d{4})-(\d{1,2})-(\d{1,2})',
                # YYYY.MM.DD
                r'(\d{4})\.(\d{1,2})\.(\d{1,2})',
                # MM/DD/YYYY
                r'(\d{1,2})/(\d{1,2})/(\d{4})',
            ]
            
            for pattern in absolute_date_patterns:
                match = re.search(pattern, relative_time)
                if match:
                    if pattern == r'(\d{1,2})/(\d{1,2})/(\d{4})':
                        month, day, year = match.groups()
                        return datetime(int(year), int(month), int(day))
                    else:
                        year, month, day = match.groups()[:3]  # 只取前三個組（年月日）
                        return datetime(int(year), int(month), int(day))
            
            # 匹配相對時間格式
            relative_patterns = [
                (r'(\d+)\s*分鐘前', lambda x: current_time - timedelta(minutes=int(x))),
                (r'(\d+)\s*小時前', lambda x: current_time - timedelta(hours=int(x))),
                (r'(\d+)\s*天前', lambda x: current_time - timedelta(days=int(x))),
                (r'(\d+)\s*週前', lambda x: current_time - timedelta(weeks=int(x))),
                (r'(\d+)\s*個月前', lambda x: current_time - timedelta(days=int(x)*30)),
                (r'(\d+)\s*年前', lambda x: current_time - timedelta(days=int(x)*365)),
                (r'剛剛', lambda x: current_time),
                (r'今天', lambda x: current_time.replace(hour=12, minute=0, second=0, microsecond=0)),
                (r'昨天', lambda x: (current_time - timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)),
            ]
            
            for pattern, time_func in relative_patterns:
                match = re.search(pattern, relative_time)
                if match:
                    if pattern == r'剛剛' or pattern == r'今天' or pattern == r'昨天':
                        return time_func(None)
                    else:
                        value = int(match.group(1))
                        return time_func(value)
            
            # 如果無法解析，返回None
            logger.warning(f"⚠️ 無法解析時間格式: {relative_time}")
            return None
            
        except Exception as e:
            logger.error(f"❌ 轉換時間失敗: {relative_time}, 錯誤: {e}")
            return None
    
    def extract_date_from_title(self, title: str) -> Optional[datetime]:
        """從標題中提取日期"""
        try:
            if not title:
                return None
                
            # 匹配日期格式
            patterns = [
                r'(\d{4})\.(\d{1,2})\.(\d{1,2})',  # YYYY.MM.DD
                r'(\d{4})-(\d{1,2})-(\d{1,2})',   # YYYY-MM-DD
                r'(\d{4})/(\d{1,2})/(\d{1,2})',   # YYYY/MM/DD
                r'(\d{1,2})/(\d{1,2})/(\d{4})',   # MM/DD/YYYY
            ]
            
            for pattern in patterns:
                match = re.search(pattern, title)
                if match:
                    if pattern == r'(\d{1,2})/(\d{1,2})/(\d{4})':
                        month, day, year = match.groups()
                        return datetime(int(year), int(month), int(day))
                    else:
                        year, month, day = match.groups()
                        return datetime(int(year), int(month), int(day))
            
            return None
            
        except Exception as e:
            logger.error(f"❌ 從標題提取日期失敗: {title}, 錯誤: {e}")
            return None
    
    def get_user_latest_date(self, alldata: List[Dict]) -> Dict[str, datetime]:
        """獲取每個用戶的最新日期"""
        user_dates = {}
        
        for item in alldata:
            if not isinstance(item, dict):
                continue
                
            # 獲取用戶ID
            user_id = item.get('用戶', '') or item.get('user', '')
            if not user_id:
                continue
            
            # 獲取日期
            date_obj = None
            
            # 1. 優先使用日期字段
            date_str = item.get('日期', '')
            if date_str:
                date_obj = self.convert_relative_time_to_date(date_str)
            
            # 2. 如果沒有日期字段，從標題提取
            if not date_obj:
                title = item.get('標題', '') or item.get('title', '')
                if title:
                    date_obj = self.extract_date_from_title(title)
            
            # 3. 更新用戶的最新日期
            if date_obj:
                if user_id not in user_dates or date_obj > user_dates[user_id]:
                    user_dates[user_id] = date_obj
        
        return user_dates
    
    def fix_legislator_dates(self, legislator_name: str) -> bool:
        """修復單個立委的日期信息"""
        try:
            # 讀取 alldata
            alldata_file = os.path.join(self.alldata_dir, f"{legislator_name}.json")
            if not os.path.exists(alldata_file):
                logger.warning(f"⚠️ 找不到 alldata 文件: {alldata_file}")
                return False
            
            with open(alldata_file, 'r', encoding='utf-8') as f:
                alldata = json.load(f)
            
            # 讀取 final_data
            final_data_file = os.path.join(self.final_data_dir, f"{legislator_name}_使用者分析.json")
            if not os.path.exists(final_data_file):
                logger.warning(f"⚠️ 找不到 final_data 文件: {final_data_file}")
                return False
            
            with open(final_data_file, 'r', encoding='utf-8') as f:
                final_data = json.load(f)
            
            # 獲取用戶最新日期
            user_dates = self.get_user_latest_date(alldata)
            logger.info(f"📊 {legislator_name}: 找到 {len(user_dates)} 個用戶的日期信息")
            
            # 更新 final_data
            updated_count = 0
            for item in final_data:
                if isinstance(item, dict):
                    user_id = item.get('使用者', '')
                    if user_id in user_dates:
                        # 添加日期字段
                        item['日期'] = user_dates[user_id].strftime('%Y-%m-%d')
                        updated_count += 1
            
            # 保存更新後的 final_data
            with open(final_data_file, 'w', encoding='utf-8') as f:
                json.dump(final_data, f, ensure_ascii=False, indent=2)
            
            logger.info(f"✅ {legislator_name}: 成功更新 {updated_count} 條記錄的日期信息")
            return True
            
        except Exception as e:
            logger.error(f"❌ 修復 {legislator_name} 日期失敗: {e}")
            return False
    
    def fix_all_legislators(self) -> Dict[str, bool]:
        """修復所有立委的日期信息"""
        results = {}
        
        # 獲取所有立委
        legislators = []
        for file in os.listdir(self.final_data_dir):
            if file.endswith('_使用者分析.json'):
                legislator_name = file.replace('_使用者分析.json', '')
                legislators.append(legislator_name)
        
        logger.info(f"🔧 開始修復 {len(legislators)} 位立委的日期信息...")
        
        for legislator in legislators:
            success = self.fix_legislator_dates(legislator)
            results[legislator] = success
        
        # 統計結果
        success_count = sum(1 for success in results.values() if success)
        logger.info(f"🎉 修復完成: 成功 {success_count}/{len(legislators)} 位立委")
        
        return results

def main():
    """主函數"""
    fixer = DateFixer()
    results = fixer.fix_all_legislators()
    
    # 顯示詳細結果
    print("\n📋 修復結果詳情:")
    for legislator, success in results.items():
        status = "✅ 成功" if success else "❌ 失敗"
        print(f"  {legislator}: {status}")

if __name__ == "__main__":
    main() 