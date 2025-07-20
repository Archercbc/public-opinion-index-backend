#!/usr/bin/env python3
"""
重新更新所有立委數據到MongoDB
包括文字雲、情緒分析、聲量統計等
"""

import os
import sys
import logging
from simple_wordcloud_analyzer import SimpleWordcloudAnalyzer

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def update_all_legislators():
    """更新所有立委數據到MongoDB"""
    
    print("🔄 開始重新更新所有立委數據到MongoDB...")
    
    # 創建分析器實例
    analyzer = SimpleWordcloudAnalyzer()
    
    # 獲取所有有數據的立委
    legislators_with_data = analyzer.get_legislators_with_gaps()
    
    if not legislators_with_data:
        print("❌ 沒有找到任何立委數據")
        return False
    
    print(f"📊 找到 {len(legislators_with_data)} 位立委有數據")
    print(f"👥 立委列表: {', '.join(legislators_with_data)}")
    
    # 分析所有立委
    print("\n🚀 開始分析所有立委...")
    results = analyzer.analyze_all_legislators(legislators_with_data)
    
    if results:
        print(f"\n✅ 成功更新 {len(results)} 位立委的數據")
        
        # 顯示統計信息
        total_comments = 0
        total_wordcloud = 0
        total_users = 0
        
        for legislator_name, result in results.items():
            if result:
                total_comments += result.get('total_stats', {}).get('total_comments', 0)
                total_wordcloud += len(result.get('wordcloud', []))
                total_users += len(result.get('users', []))
                print(f"  ✅ {legislator_name}: {result.get('total_stats', {}).get('total_comments', 0)} 評論, {len(result.get('wordcloud', []))} 文字雲, {len(result.get('users', []))} 用戶")
        
        print(f"\n📊 總統計:")
        print(f"  📝 總評論數: {total_comments}")
        print(f"  ☁️ 總文字雲關鍵詞: {total_wordcloud}")
        print(f"  👥 總用戶數: {total_users}")
        
        return True
    else:
        print("❌ 更新失敗")
        return False

def main():
    """主函數"""
    try:
        success = update_all_legislators()
        if success:
            print("\n🎉 所有立委數據更新完成！")
        else:
            print("\n❌ 更新失敗")
            return 1
        return 0
    except Exception as e:
        logger.error(f"更新過程中發生錯誤: {e}")
        import traceback
        logger.error(f"詳細錯誤: {traceback.format_exc()}")
        return 1

if __name__ == "__main__":
    sys.exit(main()) 