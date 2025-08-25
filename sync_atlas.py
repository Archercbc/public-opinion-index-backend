#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
簡單的Atlas同步腳本
"""

import os
import sys
from datetime import datetime

# 添加當前目錄到Python路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

from legislators_updater import LegislatorsUpdater

def main():
    """主函數"""
    print(" 開始Atlas同步...")
    print(f"⏰ 開始時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    try:
        # 創建更新器實例
        print("🔧 創建LegislatorsUpdater實例...")
        updater = LegislatorsUpdater()
        
        # 檢查Atlas連接
        if updater.atlas_legislators_collection is None:
            print("❌ Atlas MongoDB未連接，無法同步")
            return False
        
        print("✅ Atlas MongoDB連接成功")
        
        # 獲取所有立委
        legislators = updater.load_legislators()
        print(f"📋 找到 {len(legislators)} 位立委")
        
        # 執行同步
        print("🔄 開始同步到Atlas...")
        updater._sync_to_atlas(legislators)
        
        print("✅ 同步完成！")
        return True
        
    except Exception as e:
        print(f"❌ 同步失敗: {e}")
        import traceback
        traceback.print_exc()
        return False
        
    finally:
        try:
            if 'updater' in locals():
                updater.close()
                print("🔌 連接已關閉")
        except Exception as e:
            print(f"⚠️ 關閉連接時出錯: {e}")

if __name__ == "__main__":
    print("🚀 簡單Atlas同步腳本")
    result = main()
    print(f"\n⏰ 結束時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    if result:
        print(" 同步成功！")
    else:
        print("❌ 同步失敗")