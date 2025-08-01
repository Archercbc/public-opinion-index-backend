#!/usr/bin/env python3
"""
測試MongoDB並行更新功能
"""

import os
import sys
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

# 添加項目根目錄到 Python 路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)

from main import update_legislators_parallel, get_legislators_with_data

def test_parallel_update():
    """測試並行更新功能"""
    print("🧪 開始測試MongoDB並行更新功能...")
    print("=" * 60)
    
    # 獲取有數據的立委
    legislators_with_data = get_legislators_with_data()
    
    if not legislators_with_data:
        print("❌ 沒有找到任何立委數據")
        return
    
    print(f"📊 找到 {len(legislators_with_data)} 位有數據的立委")
    print(f"📋 立委列表: {legislators_with_data[:5]}{'...' if len(legislators_with_data) > 5 else ''}")
    
    # 測試不同的並行數量
    test_configs = [
        {"max_workers": 2, "description": "2個執行緒"},
        {"max_workers": 4, "description": "4個執行緒"},
        {"max_workers": 8, "description": "8個執行緒"}
    ]
    
    for config in test_configs:
        print(f"\n🚀 測試 {config['description']} 並行更新...")
        print("-" * 40)
        
        start_time = time.time()
        
        # 執行並行更新
        result = update_legislators_parallel(
            target_legislators=legislators_with_data,
            max_workers=config['max_workers']
        )
        
        end_time = time.time()
        total_time = end_time - start_time
        
        print(f"\n📈 {config['description']} 測試結果:")
        print(f"   總耗時: {total_time:.2f}秒")
        print(f"   成功更新: {result['success_count']}")
        print(f"   更新失敗: {result['failed_count']}")
        print(f"   平均時間: {result['avg_time_per_leg']:.2f}秒/立委")
        
        if result['failed_legislators']:
            print(f"   失敗立委: {', '.join(result['failed_legislators'])}")
        
        # 計算效率提升
        if config['max_workers'] > 1:
            estimated_sequential_time = result['avg_time_per_leg'] * len(legislators_with_data)
            speedup = estimated_sequential_time / total_time
            print(f"   效率提升: {speedup:.2f}x")
    
    print("\n✅ 並行更新測試完成！")

def test_single_legislator():
    """測試單個立委更新"""
    print("\n🧪 測試單個立委更新...")
    
    legislators_with_data = get_legislators_with_data()
    if not legislators_with_data:
        print("❌ 沒有找到任何立委數據")
        return
    
    test_legislator = legislators_with_data[0]
    print(f"📋 測試立委: {test_legislator}")
    
    start_time = time.time()
    
    from main import update_legislator_parallel
    result = update_legislator_parallel(test_legislator)
    
    end_time = time.time()
    total_time = end_time - start_time
    
    print(f"⏱️  單個立委更新耗時: {total_time:.2f}秒")
    print(f"📊 更新結果: {'成功' if result[1] else '失敗'}")
    
    if not result[1]:
        print(f"❌ 錯誤詳情: {result[2]}")

if __name__ == "__main__":
    print("🎯 MongoDB並行更新功能測試")
    print("=" * 60)
    
    try:
        # 測試單個立委更新
        test_single_legislator()
        
        # 測試並行更新
        test_parallel_update()
        
        print("\n🎉 所有測試完成！")
        
    except KeyboardInterrupt:
        print("\n⚠️ 測試被用戶中斷")
    except Exception as e:
        print(f"\n❌ 測試過程中發生錯誤: {e}")
        import traceback
        traceback.print_exc()
    
    input("\n按 Enter 鍵退出...") 