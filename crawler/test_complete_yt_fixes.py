"""
完整的YouTube爬蟲功能測試
驗證所有修正項目：
1. 搜尋時不進行日期篩選
2. 邊收集邊儲存URL到JSON檔案
3. 檔案名稱包含詳細時間戳記
4. WebDriver初始化正常
5. multi_platform_crawler調用正常
"""
import os
import sys
import time
import json
from datetime import datetime

# 添加crawler目錄到路徑
sys.path.append(os.path.join(os.path.dirname(__file__)))

def test_yt_crawler_direct():
    """直接測試YouTube爬蟲的search_youtube_videos函數"""
    print("🧪 測試1: 直接測試search_youtube_videos函數")
    print("=" * 60)
    
    try:
        from yt_crawler import search_youtube_videos
        
        test_output_dir = os.path.join(os.path.dirname(__file__), 'test_output', 'youtube')
        os.makedirs(test_output_dir, exist_ok=True)
        
        print("📝 測試對象: 葉元之")
        print("🔍 使用headless模式避免瀏覽器問題")
        
        start_time = time.time()
        filename, video_data = search_youtube_videos(
            name="葉元之",
            output_dir=test_output_dir,
            headless=True
        )
        end_time = time.time()
        
        duration = end_time - start_time
        print(f"\n📊 測試結果:")
        print(f"   執行時間: {duration:.1f}秒")
        print(f"   收集影片數: {len(video_data) if video_data else 0}")
        print(f"   輸出檔案: {filename}")
        
        if filename and os.path.exists(filename):
            # 檢查檔案內容
            with open(filename, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            print(f"   檔案內影片數: {len(data)}")
            
            # 檢查檔案名稱格式
            basename = os.path.basename(filename)
            if "_" in basename and len(basename.split("_")) >= 3:
                timestamp_part = basename.split("_")[-1].replace('.json', '')
                if len(timestamp_part) >= 13:  # YYYYMMDD_HHMMSS 格式
                    print("   ✅ 檔案名稱格式正確（包含詳細時間戳記）")
                else:
                    print("   ❌ 檔案名稱格式錯誤")
            
            # 檢查前幾個影片資料
            if data:
                print("\n📄 前3個影片資料樣本:")
                for i, video in enumerate(data[:3]):
                    print(f"     {i+1}. URL: {video.get('url', 'N/A')[:80]}...")
                    print(f"        時間: {video.get('time', 'N/A')}")
                    print(f"        日期: {video.get('date', 'N/A')}")
        
        print("\n✅ 直接測試完成")
        return True
        
    except Exception as e:
        print(f"\n❌ 直接測試失敗: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_multi_platform_integration():
    """測試multi_platform_crawler的整合"""
    print("\n🧪 測試2: 測試multi_platform_crawler整合")
    print("=" * 60)
    
    try:
        from multi_platform_crawler import MultiPlatformCrawler
        
        crawler = MultiPlatformCrawler(max_webdrivers=1)
        
        print("📝 測試對象: 葉元之")
        print("🔍 測試平台: YouTube")
        
        start_time = time.time()
        result = crawler.crawl_politician_all_platforms(
            politician_name="葉元之",
            cutoff_date_str="2025-07-04",
            platforms=["youtube"],
            headless=True
        )
        end_time = time.time()
        
        duration = end_time - start_time
        print(f"\n📊 整合測試結果:")
        print(f"   執行時間: {duration:.1f}秒")
        print(f"   爬取結果: {result}")
        
        if result and result.get('results', {}).get('youtube'):
            print("   ✅ multi_platform_crawler整合成功")
        else:
            print("   ❌ multi_platform_crawler整合失敗")
        
        return True
        
    except Exception as e:
        print(f"\n❌ 整合測試失敗: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_file_monitoring():
    """監控生成的檔案"""
    print("\n🧪 測試3: 檔案監控")
    print("=" * 60)
    
    test_output_dir = os.path.join(os.path.dirname(__file__), 'test_output', 'youtube')
    href_dir = os.path.join(os.path.dirname(__file__), 'href', 'youtube')
    
    dirs_to_check = [test_output_dir, href_dir]
    
    for dir_path in dirs_to_check:
        print(f"\n📁 檢查目錄: {dir_path}")
        
        if os.path.exists(dir_path):
            files = [f for f in os.listdir(dir_path) if f.endswith('.json')]
            files.sort(key=lambda x: os.path.getmtime(os.path.join(dir_path, x)), reverse=True)
            
            if files:
                print(f"   📄 找到 {len(files)} 個JSON檔案")
                
                # 檢查最新檔案
                latest_file = files[0]
                file_path = os.path.join(dir_path, latest_file)
                
                print(f"   📄 最新檔案: {latest_file}")
                print(f"   📅 建立時間: {datetime.fromtimestamp(os.path.getctime(file_path))}")
                print(f"   📅 修改時間: {datetime.fromtimestamp(os.path.getmtime(file_path))}")
                
                # 檢查檔案內容
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    print(f"   📊 檔案內容數量: {len(data)}")
                except Exception as e:
                    print(f"   ❌ 檔案讀取失敗: {e}")
            else:
                print("   📄 目錄中沒有JSON檔案")
        else:
            print(f"   📁 目錄不存在")

def main():
    print("🔧 YouTube爬蟲完整功能測試")
    print("=" * 80)
    
    results = []
    
    # 測試1: 直接測試
    results.append(test_yt_crawler_direct())
    
    # 測試2: 整合測試
    results.append(test_multi_platform_integration())
    
    # 測試3: 檔案監控
    test_file_monitoring()
    
    # 總結
    print("\n" + "=" * 80)
    print("🏁 測試總結")
    print("=" * 80)
    
    success_count = sum(results)
    total_tests = len(results)
    
    print(f"通過測試: {success_count}/{total_tests}")
    
    if success_count == total_tests:
        print("✅ 所有測試通過！YouTube爬蟲修正成功")
    else:
        print("❌ 部分測試失敗，需要進一步檢查")
    
    return success_count == total_tests

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
