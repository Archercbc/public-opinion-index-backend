#!/usr/bin/env python3
"""
重新生成final_data文件，使用修正後的平台識別邏輯
"""

import os
import sys
import json
from pathlib import Path

# 添加crawler目錄到路徑
sys.path.append(os.path.join(os.path.dirname(__file__), 'crawler'))

from gemini_emo_user import process_user_data, analyze_legislators_emotions

def regenerate_final_data():
    """重新生成所有立委的final_data文件"""
    
    print("🔄 開始重新生成final_data文件...")
    
    # 獲取所有有gemini_format.json的立委
    user_data_dir = "crawler/processed/user_data"
    final_data_dir = "crawler/processed/final_data"
    
    if not os.path.exists(user_data_dir):
        print(f"❌ 目錄不存在: {user_data_dir}")
        return
    
    # 確保final_data目錄存在
    os.makedirs(final_data_dir, exist_ok=True)
    
    # 獲取所有gemini_format.json文件
    gemini_files = [f for f in os.listdir(user_data_dir) if f.endswith('_gemini_format.json')]
    
    if not gemini_files:
        print("❌ 沒有找到gemini_format.json文件")
        return
    
    print(f"📊 找到 {len(gemini_files)} 個立委的數據文件")
    
    # 處理每個立委
    for gemini_file in gemini_files:
        legislator_name = gemini_file.replace('_gemini_format.json', '')
        print(f"\n🔄 處理立委: {legislator_name}")
        
        try:
            # 使用修正後的process_user_data函數
            input_path = os.path.join(user_data_dir, gemini_file)
            user_data = process_user_data(input_path, legislator_name, "國民黨", "民進黨")
            
            if not user_data:
                print(f"⚠️ {legislator_name}: 沒有用戶數據")
                continue
            
            print(f"✅ {legislator_name}: 處理了 {len(user_data)} 位用戶數據")
            
            # 檢查平台識別結果
            youtube_count = 0
            ptt_count = 0
            other_count = 0
            
            for user, content in user_data.items():
                lines = content.split('\n')
                for line in lines:
                    if line.startswith('平台：'):
                        platform = line.replace('平台：', '')
                        if platform == 'youtube':
                            youtube_count += 1
                        elif platform == 'ptt':
                            ptt_count += 1
                        else:
                            other_count += 1
                        break
            
            print(f"📱 平台統計: YouTube={youtube_count}, PTT={ptt_count}, 其他={other_count}")
            
        except Exception as e:
            print(f"❌ {legislator_name}: 處理失敗 - {e}")
    
    print("\n🎉 final_data重新生成完成！")
    print("💡 現在可以運行 main.py --wordcloud-only 來更新MongoDB")

if __name__ == "__main__":
    regenerate_final_data() 