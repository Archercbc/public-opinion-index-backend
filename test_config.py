#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
配置測試腳本 - 驗證MongoDB配置是否正確
"""

import os
import sys

# 添加當前目錄到Python路徑
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

def test_config():
    """測試配置"""
    print("🧪 開始測試配置...")
    
    try:
        # 測試導入配置
        from config import get_config, get_mongo_config
        
        print("✅ 成功導入配置模組")
        
        # 測試獲取配置類
        config_class = get_config()
        print(f"✅ 成功獲取配置類: {config_class}")
        
        # 測試獲取配置實例
        config_instance = config_class()
        print(f"✅ 成功獲取配置實例: {config_instance}")
        
        # 測試MongoDB配置
        mongo_config = get_mongo_config()
        print("✅ 成功獲取MongoDB配置")
        print(f"  - URI: {mongo_config['MONGODB_URI'][:20]}...")
        print(f"  - 資料庫: {mongo_config['MONGODB_DBNAME']}")
        print(f"  - 選項數量: {len(mongo_config['MONGODB_OPTIONS'])}")
        
        # 檢查關鍵屬性
        print("\n🔍 檢查配置屬性:")
        print(f"  - MONGODB_APP_NAME: {config_instance.MONGODB_APP_NAME}")
        print(f"  - MONGODB_MAX_POOL_SIZE: {config_instance.MONGODB_MAX_POOL_SIZE}")
        print(f"  - MONGODB_CONNECT_TIMEOUT_MS: {config_instance.MONGODB_CONNECT_TIMEOUT_MS}")
        print(f"  - ENV: {config_instance.ENV}")
        
        print("\n✅ 所有配置測試通過！")
        
    except Exception as e:
        print(f"❌ 配置測試失敗: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    test_config()
