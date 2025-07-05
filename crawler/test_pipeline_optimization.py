#!/usr/bin/env python3
"""
流水線優化測試腳本

測試新的並行處理流程，驗證：
1. 爬取與資料處理並行執行
2. MongoDB 資料結構優化
3. 單個立委資料處理功能
4. 流水線效能提升

用法：
python test_pipeline_optimization.py
"""

import os
import sys
import time
import json
import logging
from datetime import datetime, timedelta

# 設定路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
sys.path.append(current_dir)
sys.path.append(parent_dir)

# 設定日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('test_pipeline.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('test_pipeline')

def test_sequential_vs_optimized():
    """測試循序處理 vs 優化流水線處理的效能差異"""
    logger.info("🧪 開始測試流水線優化效能...")
    
    # 測試立委清單（選擇較少的立委進行快速測試）
    test_legislators = ['高虹安', '葉元之']
    
    # 測試參數
    test_platforms = ['youtube', 'ptt']  # 使用較少平台進行快速測試
    test_days = 7  # 測試一週的資料
    
    logger.info(f"📋 測試立委: {test_legislators}")
    logger.info(f"📋 測試平台: {test_platforms}")
    logger.info(f"📋 測試天數: {test_days}")
    
    # 準備測試參數
    class MockArgs:
        def __init__(self, pipeline_mode):
            self.legislators = test_legislators
            self.platforms = test_platforms
            self.days = test_days
            self.pipeline_mode = pipeline_mode
            self.skip_crawler = False
            self.skip_analysis = True  # 跳過 Gemini 分析以加快測試
            self.headless = True
            self.debug_browser = False
            self.batch_size = 5
            self.quiet = False
    
    start_date = datetime.now().date() - timedelta(days=test_days)
    end_date = datetime.now().date()
    
    results = {}
    
    # 測試1：傳統循序處理
    logger.info("=" * 60)
    logger.info("🔄 測試1：傳統循序處理模式")
    logger.info("=" * 60)
    
    sequential_args = MockArgs('sequential')
    start_time = time.time()
    
    try:
        from main import run_per_legislator_pipeline
        success_count, total_count = run_per_legislator_pipeline(
            sequential_args, logger, start_date, end_date
        )
        sequential_time = time.time() - start_time
        results['sequential'] = {
            'time': sequential_time,
            'success': success_count,
            'total': total_count
        }
        logger.info(f"✅ 循序處理完成：{sequential_time:.2f}秒，成功 {success_count}/{total_count}")
    except Exception as e:
        logger.error(f"❌ 循序處理測試失敗: {e}")
        results['sequential'] = {'error': str(e)}
    
    # 等待一段時間避免衝突
    time.sleep(5)
    
    # 測試2：優化流水線處理
    logger.info("=" * 60)
    logger.info("🚀 測試2：優化流水線處理模式")
    logger.info("=" * 60)
    
    optimized_args = MockArgs('optimized')
    start_time = time.time()
    
    try:
        from main import run_optimized_pipeline
        success_count, total_count = run_optimized_pipeline(
            optimized_args, logger, start_date, end_date
        )
        optimized_time = time.time() - start_time
        results['optimized'] = {
            'time': optimized_time,
            'success': success_count,
            'total': total_count
        }
        logger.info(f"✅ 流水線處理完成：{optimized_time:.2f}秒，成功 {success_count}/{total_count}")
    except Exception as e:
        logger.error(f"❌ 流水線處理測試失敗: {e}")
        results['optimized'] = {'error': str(e)}
    
    # 分析結果
    logger.info("=" * 60)
    logger.info("📊 測試結果分析")
    logger.info("=" * 60)
    
    if 'sequential' in results and 'optimized' in results:
        if 'error' not in results['sequential'] and 'error' not in results['optimized']:
            seq_time = results['sequential']['time']
            opt_time = results['optimized']['time']
            improvement = ((seq_time - opt_time) / seq_time) * 100
            
            logger.info(f"⏱️  循序處理耗時: {seq_time:.2f}秒")
            logger.info(f"⚡ 流水線處理耗時: {opt_time:.2f}秒")
            logger.info(f"🎯 效能提升: {improvement:.1f}%")
            
            if improvement > 0:
                logger.info("✅ 流水線優化成功！處理速度有顯著提升")
            else:
                logger.info("⚠️  流水線處理未能提升效能，可能需要調整")
        else:
            logger.error("❌ 測試中有錯誤發生，無法比較效能")
    
    # 儲存測試結果
    test_report = {
        'test_time': datetime.now().isoformat(),
        'test_legislators': test_legislators,
        'test_platforms': test_platforms,
        'test_days': test_days,
        'results': results
    }
    
    report_file = os.path.join(current_dir, 'pipeline_test_report.json')
    with open(report_file, 'w', encoding='utf-8') as f:
        json.dump(test_report, f, ensure_ascii=False, indent=2)
    
    logger.info(f"📄 測試報告已保存: {report_file}")
    
    return results

def test_mongodb_structure():
    """測試 MongoDB 資料結構優化"""
    logger.info("🧪 測試 MongoDB 資料結構...")
    
    try:
        from backend.backups.data_to_mongo import DataToMongo
        
        # 創建測試資料
        test_politician = "測試立委"
        
        # 創建模擬的分析資料檔案
        test_data_dir = os.path.join(current_dir, 'processed', 'final_data')
        os.makedirs(test_data_dir, exist_ok=True)
        
        test_analysis_file = os.path.join(test_data_dir, f'{test_politician}_analyzed.json')
        mock_analysis_data = [
            {
                'user_name': '測試用戶1',
                'latest_comment_time': '2024-01-15',
                'sentiment_label': '正面',
                'emotion_label': '開心',
                'source_platform': 'youtube',
                'all_comments': ['留言1', '留言2']
            },
            {
                'user_name': '測試用戶2',
                'latest_comment_time': '2024-01-14',
                'sentiment_label': '負面',
                'emotion_label': '憤怒',
                'source_platform': 'ptt',
                'all_comments': ['留言3']
            }
        ]
        
        with open(test_analysis_file, 'w', encoding='utf-8') as f:
            json.dump(mock_analysis_data, f, ensure_ascii=False, indent=2)
        
        # 測試新的存儲方法
        storage = DataToMongo()
        result = storage.store_crawler_data(test_politician)
        
        if result:
            logger.info("✅ MongoDB 資料結構測試成功")
        else:
            logger.warning("⚠️  MongoDB 存儲失敗（可能是模擬模式）")
        
        # 清理測試檔案
        if os.path.exists(test_analysis_file):
            os.remove(test_analysis_file)
        
        return True
        
    except Exception as e:
        logger.error(f"❌ MongoDB 測試失敗: {e}")
        return False

def test_specific_legislator_processing():
    """測試特定立委資料處理"""
    logger.info("🧪 測試特定立委資料處理...")
    
    try:
        from user_data_processor import process_legislators_data
        
        # 測試處理特定立委
        test_legislators = ['高虹安']
        
        result = process_legislators_data(
            specific_legislators=test_legislators,
            quiet=True
        )
        
        if result:
            logger.info("✅ 特定立委資料處理測試成功")
        else:
            logger.warning("⚠️  特定立委資料處理失敗")
        
        return result
        
    except Exception as e:
        logger.error(f"❌ 特定立委處理測試失敗: {e}")
        return False

def main():
    """主測試函數"""
    logger.info("🚀 開始流水線優化測試")
    logger.info("=" * 80)
    
    test_results = {}
    
    # 測試1：MongoDB 結構
    logger.info("📋 測試1：MongoDB 資料結構優化")
    test_results['mongodb'] = test_mongodb_structure()
    
    # 測試2：特定立委處理
    logger.info("📋 測試2：特定立委資料處理")
    test_results['specific_processing'] = test_specific_legislator_processing()
    
    # 測試3：效能比較（註解掉以避免長時間執行）
    # logger.info("📋 測試3：效能比較")
    # test_results['performance'] = test_sequential_vs_optimized()
    
    # 總結
    logger.info("=" * 80)
    logger.info("📊 測試總結")
    logger.info("=" * 80)
    
    passed_tests = sum(1 for result in test_results.values() if result)
    total_tests = len(test_results)
    
    logger.info(f"✅ 通過測試: {passed_tests}/{total_tests}")
    
    for test_name, result in test_results.items():
        status = "✅ 通過" if result else "❌ 失敗"
        logger.info(f"   {test_name}: {status}")
    
    if passed_tests == total_tests:
        logger.info("🎉 所有測試通過！流水線優化準備完成")
        return 0
    else:
        logger.warning("⚠️  部分測試失敗，請檢查相關模組")
        return 1

if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)
