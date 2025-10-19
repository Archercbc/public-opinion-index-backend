#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
修復 ChromeDriver 權限問題腳本
解決 ChromeDriver 執行檔權限不足的問題
"""

import os
import sys
import logging
import stat
import shutil
from pathlib import Path

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

def fix_chromedriver_permissions():
    """修復 ChromeDriver 權限問題"""
    
    logger.info("🔧 開始修復 ChromeDriver 權限問題...")
    
    # 可能的 ChromeDriver 路徑
    possible_paths = [
        os.path.expanduser("~/.wdm/drivers/chromedriver"),
        os.path.expanduser("~/.wdm/drivers/chromedriver/win64"),
        os.path.expanduser("~/.wdm/drivers/chromedriver/win64/*/chromedriver.exe"),
        "chromedriver.exe",
        "./chromedriver.exe"
    ]
    
    chromedriver_paths = []
    
    # 搜尋 ChromeDriver 執行檔
    for path_pattern in possible_paths:
        if "*" in path_pattern:
            # 處理通配符路徑
            import glob
            matches = glob.glob(path_pattern)
            chromedriver_paths.extend(matches)
        else:
            if os.path.exists(path_pattern):
                chromedriver_paths.append(path_pattern)
    
    if not chromedriver_paths:
        logger.warning("⚠️ 沒有找到 ChromeDriver 執行檔")
        logger.info("💡 建議解決方案:")
        logger.info("1. 手動下載 ChromeDriver 並放到專案目錄")
        logger.info("2. 使用 webdriver-manager 自動管理")
        return False
    
    logger.info(f"🔍 找到 {len(chromedriver_paths)} 個 ChromeDriver 執行檔")
    
    fixed_count = 0
    
    for chromedriver_path in chromedriver_paths:
        try:
            logger.info(f"🔧 修復權限: {chromedriver_path}")
            
            # 檢查檔案是否存在
            if not os.path.exists(chromedriver_path):
                logger.warning(f"⚠️ 檔案不存在: {chromedriver_path}")
                continue
            
            # 在 Windows 上，需要確保檔案有執行權限
            if sys.platform == "win32":
                # 移除唯讀屬性
                os.chmod(chromedriver_path, stat.S_IRWXU | stat.S_IRWXG | stat.S_IRWXO)
                logger.info(f"✅ 已移除唯讀屬性: {chromedriver_path}")
                
                # 嘗試複製到當前目錄（避免權限問題）
                current_dir = os.getcwd()
                target_path = os.path.join(current_dir, "chromedriver.exe")
                
                if chromedriver_path != target_path:
                    try:
                        shutil.copy2(chromedriver_path, target_path)
                        logger.info(f"✅ 已複製到當前目錄: {target_path}")
                        fixed_count += 1
                    except Exception as e:
                        logger.warning(f"⚠️ 複製失敗: {e}")
                else:
                    fixed_count += 1
            else:
                # 在 Unix 系統上，添加執行權限
                os.chmod(chromedriver_path, stat.S_IRWXU | stat.S_IRWXG | stat.S_IRWXO)
                logger.info(f"✅ 已添加執行權限: {chromedriver_path}")
                fixed_count += 1
                
        except Exception as e:
            logger.error(f"❌ 修復權限失敗 {chromedriver_path}: {e}")
    
    if fixed_count > 0:
        logger.info(f"✅ 成功修復 {fixed_count} 個 ChromeDriver 執行檔的權限")
        return True
    else:
        logger.warning("⚠️ 沒有成功修復任何 ChromeDriver 執行檔")
        return False

def install_webdriver_manager():
    """安裝 webdriver-manager 來自動管理 ChromeDriver"""
    try:
        import subprocess
        import sys
        
        logger.info("📦 安裝 webdriver-manager...")
        
        result = subprocess.run([
            sys.executable, "-m", "pip", "install", "webdriver-manager"
        ], capture_output=True, text=True)
        
        if result.returncode == 0:
            logger.info("✅ webdriver-manager 安裝成功")
            return True
        else:
            logger.error(f"❌ webdriver-manager 安裝失敗: {result.stderr}")
            return False
            
    except Exception as e:
        logger.error(f"❌ 安裝 webdriver-manager 失敗: {e}")
        return False

def create_chromedriver_fix_script():
    """創建 ChromeDriver 修復腳本"""
    script_content = '''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ChromeDriver 自動修復腳本
使用 webdriver-manager 自動下載和管理 ChromeDriver
"""

import os
import sys
import logging
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

def setup_chromedriver():
    """設置 ChromeDriver"""
    try:
        logger.info("🔧 使用 webdriver-manager 設置 ChromeDriver...")
        
        # 自動下載並設置 ChromeDriver
        service = Service(ChromeDriverManager().install())
        
        # 創建 Chrome 選項
        options = webdriver.ChromeOptions()
        options.add_argument('--headless')
        options.add_argument('--no-sandbox')
        options.add_argument('--disable-dev-shm-usage')
        options.add_argument('--disable-gpu')
        options.add_argument('--window-size=1920,1080')
        
        # 創建 WebDriver
        driver = webdriver.Chrome(service=service, options=options)
        
        logger.info("✅ ChromeDriver 設置成功")
        return driver
        
    except Exception as e:
        logger.error(f"❌ ChromeDriver 設置失敗: {e}")
        return None

if __name__ == "__main__":
    driver = setup_chromedriver()
    if driver:
        driver.quit()
        print("ChromeDriver 測試成功！")
    else:
        print("ChromeDriver 設置失敗！")
'''
    
    script_path = os.path.join(os.path.dirname(__file__), "test_chromedriver.py")
    
    try:
        with open(script_path, 'w', encoding='utf-8') as f:
            f.write(script_content)
        
        logger.info(f"✅ 已創建 ChromeDriver 測試腳本: {script_path}")
        return script_path
        
    except Exception as e:
        logger.error(f"❌ 創建測試腳本失敗: {e}")
        return None

def main():
    """主函數"""
    logger.info("🚀 開始修復 ChromeDriver 權限問題...")
    
    # 1. 嘗試修復現有 ChromeDriver 權限
    success = fix_chromedriver_permissions()
    
    # 2. 如果修復失敗，安裝 webdriver-manager
    if not success:
        logger.info("🔄 嘗試安裝 webdriver-manager 來自動管理 ChromeDriver...")
        if install_webdriver_manager():
            # 3. 創建測試腳本
            script_path = create_chromedriver_fix_script()
            if script_path:
                logger.info(f"💡 請執行以下命令測試 ChromeDriver: python {script_path}")
    
    # 4. 提供手動解決方案
    logger.info("\n💡 手動解決方案:")
    logger.info("1. 以管理員身份運行命令提示字元")
    logger.info("2. 導航到專案目錄")
    logger.info("3. 執行: python scripts/fix_chromedriver_permissions.py")
    logger.info("4. 或者手動下載 ChromeDriver 並放到專案目錄")
    
    return success

if __name__ == "__main__":
    main()
