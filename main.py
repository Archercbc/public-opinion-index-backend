#!/usr/bin/env python3
"""
社交媒體資料分析主程式

完整流程：
1. 爬蟲資料收集 (YT, PTT, Threads) - 預設不包含 Facebook
2. 資料合併整理 (all_data)
3. 用戶資料統計 (USER)
4. Gemini 情感分析 (final_data)
5. MongoDB 存儲與更新
6. 立委統計資料生成

常用指令範例：

基本用法：
    python main.py                          # 預設抓取一年資料，所有平台（除了FB）
    python main.py --days 1                 # 抓取一天資料
    python main.py --days 30                # 抓取一個月資料
    python main.py --days 7                 # 抓取一週資料        # 驗證設定
        logger.info("驗證系統設定...")
        # 簡化的設定驗證：檢查必要目錄
        try:
            os.makedirs(os.path.join(current_dir, 'logs'), exist_ok=True)
            os.makedirs(os.path.join(current_dir, 'crawler', 'data'), exist_ok=True)
            logger.info("設定驗證通過")
            if args.validate_only:
                logger.info("✅ 驗證模式：系統設定正常")
                return 0
        except Exception as e:
            logger.error(f"設定驗證失敗: {e}")
            if args.validate_only:
                return 1
            logger.warning("繼續執行，但可能遇到問題...") python main.py --date-range 2024-01-01 2024-12-31    # 指定完整年度
    python main.py --date-range 2024-06-01 2024-06-30    # 指定月份
    python main.py --date-range 2024-07-01 2024-07-03    # 指定幾天

選擇特定平台：
    python main.py --platforms youtube ptt              # 只爬 YouTube 和 PTT
    python main.py --platforms youtube                  # 只爬 YouTube
    python main.py --platforms ptt threads             # 只爬 PTT 和 Threads
    python main.py --platforms facebook                # 只爬 Facebook（需手動啟用）

選擇特定立委：
    python main.py --legislators 高虹安                 # 只處理高虹安的資料
    python main.py --legislators 高虹安 柯文哲          # 處理多個立委
    python main.py --legislators 高虹安 --days 30      # 處理特定立委的30天資料

跳過特定步驟：
    python main.py --skip-crawler                       # 跳過爬蟲，處理現有資料
    python main.py --skip-analysis                      # 跳過 Gemini 分析
    python main.py --skip-crawler --skip-analysis       # 只做資料整理和 MongoDB 更新

強制重新處理：
    python main.py --force-reprocess                    # 強制重新處理所有資料
    python main.py --force-reprocess --legislators 高虹安  # 強制重新處理特定立委

效能調整：
    python main.py --batch-size 10                      # Gemini 分析批次大小 (預設: 5)
    python main.py --batch-size 1 --legislators 高虹安    # 單一立委小批次處理

備份和報告：
    python main.py --enable-backup                      # 啟用 MongoDB 備份
    python main.py --save-report                        # 儲存詳細執行報告
    python main.py --enable-backup --save-report        # 同時啟用備份和報告

安靜模式：
    python main.py --quiet                              # 減少輸出訊息
    python main.py --quiet --days 1                     # 安靜模式處理一天資料

驗證模式：
    python main.py --validate-only                      # 只檢查設定，不執行流程

組合用法（實用範例）：
    # 重新分析特定立委的最近資料
    python main.py --days 7 --legislators 高虹安 --platforms youtube ptt --save-report

    # 重新處理一月份的現有資料（跳過爬蟲階段）
    python main.py --date-range 2024-01-01 2024-01-31 --skip-crawler --force-reprocess

    # 每日例行更新（啟用備份，安靜模式）
    python main.py --days 1 --enable-backup --quiet

    # 測試 Facebook 爬蟲（需手動在 config.py 啟用）
    python main.py --days 1 --platforms facebook --legislators 高虹安

    # 只做 Gemini 分析，不爬蟲
    python main.py --skip-crawler --legislators 高虹安 --batch-size 10

    # 強制重新處理所有立委的近一個月資料
    python main.py --days 30 --force-reprocess --enable-backup

每日維護建議：
    python main.py --days 1 --quiet                     # 每日例行更新
    python main.py --days 7 --enable-backup --quiet     # 每週備份更新
    python main.py --validate-only                      # 定期檢查系統狀態

疑難排解：
    python main.py --validate-only                      # 檢查系統設定
    python main.py --days 1 --legislators 高虹安        # 測試單一立委
    python main.py --skip-crawler --skip-analysis       # 只測試資料整理功能
    python main.py --quiet --legislators 高虹安 --days 1 --platforms youtube  # 最小測試
    python main.py --days 400 --platforms youtube ptt threads --enable-backup --save-report
    # 含備份和報告的完整版本

平台說明：
    - youtube: YouTube 留言（穩定）
    - ptt: PTT 討論（穩定）
    - threads: Meta Threads（穩定）
    - facebook: Facebook 貼文（預設關閉，需手動啟用）

注意事項：
    1. 預設不包含 Facebook 爬蟲，如需使用請修改 pipelines/config.py
    2. Gemini API 有頻率限制，建議使用適當的 batch-size
    3. 大量資料處理建議啟用 --enable-backup
    4. 每日例行更新建議使用 --quiet 模式
    5. 測試新功能建議先用單一立委和短時間範圍
"""

import os
import sys
import argparse
import logging
from datetime import datetime, timedelta

# 設置路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
crawler_dir = os.path.join(current_dir, 'crawler')
sys.path.append(current_dir)
sys.path.append(crawler_dir)

# 導入我們的精簡模組
from crawler.multi_platform_crawler import MultiPlatformCrawler
from crawler.user_data_processor import process_legislators_data
from crawler.gemini_emo_user import analyze_legislators_emotions
from crawler.data_to_mongo import DataToMongo

# 立委列表
ALL_LEGISLATORS = [
    '丁學忠', '牛煦庭', '王鴻薇', '江啟臣', '呂玉玲', '李彥秀', '林沛祥', '林思銘',
    '林德福', '邱若華', '邱鎮軍', '洪孟楷', '徐巧芯', '徐欣瑩', '馬文君', '張其祿',
    '張嘉郡', '梁文傑', '莊瑞雄', '陳玉珍', '陳建仁', '陳昭姿', '陳椒華', '陳雪生',
    '陳學聖', '曾銘宗', '游毓蘭', '黃仁', '黃國書', '黃建豪', '楊瓊瓔', '萬美玲',
    '葉元之', '廖先翔', '廖偉翔', '劉建國', '歐陽立委', '蔡培慧', '蔡適應', '賴士葆',
    '賴惠員', '鄭正鈐', '魯明哲', '顏寬恒', '羅廷瑋', '羅明才', '羅智強', '謝衣鳳',
    '高虹安'
]

# 預設平台列表（不包含 Facebook）
DEFAULT_PLATFORMS = ['youtube', 'ptt', 'threads']

# 設置日誌
def setup_logging():
    """設置日誌系統"""
    # 確保日誌目錄存在
    logs_dir = os.path.join(current_dir, 'logs')
    os.makedirs(logs_dir, exist_ok=True)
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        handlers=[
            logging.FileHandler(os.path.join(logs_dir, 'main_pipeline.log'), encoding='utf-8'),
            logging.StreamHandler()
        ]
    )
    return logging.getLogger('MainPipeline')

def parse_arguments():
    """解析命令列參數"""
    parser = argparse.ArgumentParser(description='社交媒體資料分析完整流程')
    
    # 日期範圍選項
    date_group = parser.add_mutually_exclusive_group()
    date_group.add_argument('--days', type=int, default=365,
                           help='從今天往前推算的天數 (預設: 365天)')
    date_group.add_argument('--date-range', nargs=2, metavar=('START', 'END'),
                           help='指定開始和結束日期 (格式: YYYY-MM-DD)')
    
    # 流程控制選項
    parser.add_argument('--skip-crawler', action='store_true',
                       help='跳過爬蟲階段，直接處理現有資料')
    parser.add_argument('--skip-analysis', action='store_true',
                       help='跳過 Gemini 分析階段')
    parser.add_argument('--force-reprocess', action='store_true',
                       help='強制重新處理所有資料')
    parser.add_argument('--validate-only', action='store_true',
                       help='只執行設定驗證，不執行流程')
    
    # 平台選項
    parser.add_argument('--platforms', nargs='+', 
                       choices=['youtube', 'ptt', 'facebook', 'threads'],
                       default=DEFAULT_PLATFORMS,  # 使用預設值
                       help='選擇要爬取的平台 (預設: youtube, ptt, threads)')
    
    # 立委選項
    parser.add_argument('--legislators', nargs='+',
                       help='指定處理特定立委 (預設: 處理所有立委)')
    
    # 效能選項
    parser.add_argument('--batch-size', type=int, default=5,
                       help='Gemini 分析批次大小 (預設: 5)')
    parser.add_argument('--enable-backup', action='store_true',
                       help='啟用資料備份')
    parser.add_argument('--headless', action='store_true', default=True,
                       help='使用無頭瀏覽器模式 (預設: True)')
    parser.add_argument('--debug-browser', action='store_true',
                       help='顯示瀏覽器視窗進行除錯 (相當於 --no-headless)')
    
    # 輸出選項
    parser.add_argument('--save-report', action='store_true',
                       help='儲存詳細執行報告')
    parser.add_argument('--quiet', action='store_true',
                       help='安靜模式，減少輸出')
    
    return parser.parse_args()

def calculate_date_range(args):
    """計算日期範圍"""
    if args.date_range:
        start_date = datetime.strptime(args.date_range[0], '%Y-%m-%d').date()
        end_date = datetime.strptime(args.date_range[1], '%Y-%m-%d').date()
    else:
        end_date = datetime.now().date()
        start_date = end_date - timedelta(days=args.days)
    
    return start_date, end_date

def run_per_legislator_pipeline(args, logger, start_date, end_date):
    """
    按立委逐個執行完整流程
    每個立委依序進行：爬取 → 合併 → 用戶統計 → 情感分析 → 存儲
    """
    # 處理 headless 參數
    headless_mode = args.headless and not args.debug_browser
    if args.debug_browser:
        logger.info("🔍 除錯模式：將顯示瀏覽器視窗")
    else:
        logger.info("🔇 無頭模式：瀏覽器將在背景執行")
    
    # 確定要處理的立委清單
    target_legislators = args.legislators if args.legislators else ALL_LEGISLATORS
    
    logger.info(f"開始按立委逐個處理，共 {len(target_legislators)} 位立委")
    
    # 初始化爬蟲和存儲管理器（傳遞優化參數）
    crawler = MultiPlatformCrawler(max_webdrivers=3)  # 限制最大WebDriver數量
    storage = DataToMongo()
    
    # 計算日期字串
    cutoff_date_str = start_date.strftime('%Y-%m-%d')
    
    success_count = 0
    total_count = len(target_legislators)
    
    for i, legislator in enumerate(target_legislators, 1):
        logger.info(f"\n{'='*80}")
        logger.info(f"處理立委 {i}/{total_count}: {legislator}")
        logger.info(f"{'='*80}")
        
        try:
            # 第一步：爬取資料
            if not args.skip_crawler:
                logger.info(f"🔍 第一步：爬取 {legislator} 的社交媒體資料...")
                logger.info(f"📋 目標平台: {', '.join(args.platforms)}")
                logger.info(f"🏊 WebDriver池設定: 最大{crawler.max_webdrivers}個")
                
                # 預測執行模式
                if len(args.platforms) <= crawler.max_webdrivers and len(args.platforms) > 1:
                    logger.info(f"⚡ 預期執行模式: 並行處理({len(args.platforms)}個平台同時執行)")
                else:
                    logger.info(f"🔄 預期執行模式: 串行處理(逐個平台執行)")
                
                # 使用優化的多平台爬蟲，支援 WebDriver 池管理
                crawler_result = crawler.crawl_politician_all_platforms(
                    politician_name=legislator,
                    cutoff_date_str=cutoff_date_str,
                    platforms=args.platforms,
                    headless=headless_mode  # 使用動態控制的 headless 模式
                )
                
                if crawler_result['summary']['successful_platforms'] == 0:
                    logger.warning(f"⚠️  {legislator} 所有平台爬取都失敗，跳過後續處理")
                    continue
            else:
                logger.info("跳過爬蟲階段")
            
            # 第二步：用戶資料統計
            logger.info(f"📊 第二步：處理 {legislator} 的用戶資料...")
            try:
                user_result = process_legislators_data()
                logger.info(f"✅ 用戶資料處理完成")
            except Exception as e:
                logger.warning(f"⚠️  用戶資料處理失敗: {e}")
            
            # 第三步：情感分析（如果不跳過）
            if not args.skip_analysis:
                logger.info(f"🎯 第三步：進行 {legislator} 的情感分析...")
                try:
                    analysis_result = analyze_legislators_emotions(
                        legislators=[legislator], 
                        batch_size=args.batch_size,
                        quiet=args.quiet
                    )
                    logger.info(f"✅ 情感分析完成")
                except Exception as e:
                    logger.warning(f"⚠️  情感分析失敗: {e}")
            else:
                logger.info("跳過情感分析階段")
            
            # 第四步：存儲到 MongoDB
            logger.info(f"💾 第四步：存儲 {legislator} 的資料到 MongoDB...")
            try:
                storage_result = storage.store_legislator_data(
                    politician_name=legislator,
                    platform_data={},  # 會從檔案系統讀取
                    analysis_data={}   # 會從分析結果讀取
                )
                if storage_result:
                    logger.info(f"✅ 資料存儲完成")
                else:
                    logger.warning(f"⚠️  資料存儲失敗")
            except Exception as e:
                logger.warning(f"⚠️  資料存儲失敗: {e}")
            
            success_count += 1
            logger.info(f"✅ {legislator} 處理完成 ({success_count}/{total_count})")
            
        except Exception as e:
            logger.error(f"❌ 處理 {legislator} 時發生錯誤: {e}")
            continue
    
    logger.info(f"\n{'='*80}")
    logger.info(f"所有立委處理完成！成功: {success_count}/{total_count}")
    logger.info(f"{'='*80}")
    
    return success_count, total_count

def main():
    """主流程函數"""
    # 設置日誌
    logger = setup_logging()
    
    try:
        # 解析參數
        args = parse_arguments()
        
        # 處理 headless 參數
        headless_mode = args.headless and not args.debug_browser
        if args.debug_browser:
            logger.info("🔍 除錯模式：將顯示瀏覽器視窗")
        else:
            logger.info("🔇 無頭模式：瀏覽器將在背景執行")
        
        # 驗證設定
        logger.info("驗證系統設定...")
        # 簡化的設定驗證：檢查必要目錄
        try:
            os.makedirs(os.path.join(current_dir, 'logs'), exist_ok=True)
            os.makedirs(os.path.join(current_dir, 'crawler', 'data'), exist_ok=True)
            logger.info("設定驗證通過")
            if args.validate_only:
                logger.info("✅ 驗證模式：系統設定正常")
                return 0
        except Exception as e:
            logger.error(f"設定驗證失敗: {e}")
            if args.validate_only:
                return 1
            logger.warning("繼續執行，但可能遇到問題...")
        
        # 計算日期範圍
        start_date, end_date = calculate_date_range(args)
        
        if not args.quiet:
            logger.info("=" * 60)
            logger.info("開始執行社交媒體資料分析完整流程")
            logger.info(f"日期範圍: {start_date} 到 {end_date}")
            logger.info(f"處理平台: {', '.join(args.platforms)}")
            logger.info(f"處理立委: {args.legislators if args.legislators else '全部'}")
            logger.info("處理模式: 按立委逐個完整處理")
            logger.info("=" * 60)
        
        # 執行按立委逐個處理的流程
        monitor = run_per_legislator_pipeline(args, logger, start_date, end_date)
        
        if not args.quiet:
            logger.info("=" * 60)
            logger.info("完整流程執行成功！")
            logger.info("=" * 60)
        
        return 0
        
    except KeyboardInterrupt:
        logger.warning("用戶中斷執行")
        return 1
    except Exception as e:
        logger.error(f"執行過程中發生錯誤: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return 1

if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)
