#!/usr/bin/env python3
"""
測試各平台資料合併功能

測試以下功能：
1. 檢查各平台資料目錄是否存在
2. 合併各平台資料到 alldata
3. 驗證合併結果
"""

import os
import sys
import json
from datetime import datetime

# 添加路徑
sys.path.append(os.path.dirname(__file__))

from user_data_processor import merge_platform_data, CURRENT_DIR, DATA_DIR, ALLDATA_DIR

def test_platform_data_structure():
    """測試平台資料目錄結構"""
    print("🔍 檢查平台資料目錄結構...")
    
    platforms = ['youtube', 'ptt', 'threads', 'facebook']
    
    for platform in platforms:
        platform_dir = os.path.join(DATA_DIR, platform)
        exists = os.path.exists(platform_dir)
        
        if exists:
            files = [f for f in os.listdir(platform_dir) if f.endswith('.json')]
            print(f"   ✅ {platform}: {len(files)} 個JSON檔案")
            
            # 顯示前3個檔案
            for i, file in enumerate(files[:3]):
                print(f"      📄 {file}")
        else:
            print(f"   ❌ {platform}: 目錄不存在")
    
    print()

def test_merge_function():
    """測試合併功能"""
    print("🔄 測試資料合併功能...")
    
    try:
        # 記錄合併前的狀態
        before_files = []
        if os.path.exists(ALLDATA_DIR):
            before_files = [f for f in os.listdir(ALLDATA_DIR) if f.endswith('.json')]
        
        print(f"   📊 合併前 alldata 檔案數: {len(before_files)}")
        
        # 執行合併
        merge_platform_data()
        
        # 檢查合併後的結果
        after_files = []
        if os.path.exists(ALLDATA_DIR):
            after_files = [f for f in os.listdir(ALLDATA_DIR) if f.endswith('.json')]
        
        print(f"   📊 合併後 alldata 檔案數: {len(after_files)}")
        
        # 分析合併結果
        for file in after_files[:5]:  # 檢查前5個檔案
            file_path = os.path.join(ALLDATA_DIR, file)
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            legislator_name = os.path.splitext(file)[0]
            print(f"   📄 {legislator_name}: {len(data)} 筆留言")
            
            # 統計各平台資料來源
            sources = {}
            for comment in data:
                source = comment.get('source', 'unknown')
                sources[source] = sources.get(source, 0) + 1
            
            source_str = ', '.join([f"{k}:{v}" for k, v in sources.items()])
            print(f"      🔍 來源統計: {source_str}")
        
        print("   ✅ 合併測試完成")
        return True
        
    except Exception as e:
        print(f"   ❌ 合併測試失敗: {e}")
        return False

def test_data_format():
    """測試資料格式統一性"""
    print("\n🔍 檢查資料格式統一性...")
    
    if not os.path.exists(ALLDATA_DIR):
        print("   ❌ alldata 目錄不存在")
        return False
    
    files = [f for f in os.listdir(ALLDATA_DIR) if f.endswith('.json')]
    if not files:
        print("   ❌ alldata 目錄中沒有檔案")
        return False
    
    # 檢查第一個檔案的格式
    test_file = files[0]
    file_path = os.path.join(ALLDATA_DIR, test_file)
    
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        if not isinstance(data, list):
            print(f"   ❌ 檔案格式錯誤: {test_file} 不是列表格式")
            return False
        
        if len(data) == 0:
            print(f"   ⚠️  檔案為空: {test_file}")
            return True
        
        # 檢查第一筆資料的欄位
        first_comment = data[0]
        required_fields = ['用戶', '留言內容', 'source']
        
        missing_fields = []
        for field in required_fields:
            if field not in first_comment:
                missing_fields.append(field)
        
        if missing_fields:
            print(f"   ❌ 缺少必要欄位: {missing_fields}")
            return False
        
        print(f"   ✅ 資料格式檢查通過")
        print(f"   📊 樣本檔案: {test_file}")
        print(f"   📝 欄位: {list(first_comment.keys())}")
        
        return True
        
    except Exception as e:
        print(f"   ❌ 格式檢查失敗: {e}")
        return False

def main():
    """主測試函數"""
    print("🧪 各平台資料合併功能測試")
    print("=" * 50)
    
    # 檢查目錄結構
    test_platform_data_structure()
    
    # 測試合併功能
    merge_success = test_merge_function()
    
    # 測試資料格式
    format_success = test_data_format()
    
    print("\n" + "=" * 50)
    if merge_success and format_success:
        print("✅ 所有測試通過")
    else:
        print("❌ 部分測試失敗")
    
    print(f"\n📁 輸出目錄: {ALLDATA_DIR}")

if __name__ == "__main__":
    main()
