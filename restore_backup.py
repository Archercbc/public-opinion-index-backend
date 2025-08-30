import os
import shutil
import json
import datetime
from pathlib import Path
from typing import Optional

class BackupRestorer:
    """
    備份復原工具：根據平台、日期和資料類型復原備份檔案
    """
    
    def __init__(self, base_dir: str = "."):
        # 確定當前工作目錄
        current_dir = Path.cwd()
        
        # 檢查是否在backend目錄下執行
        if (current_dir / "crawler").exists():
            # 在backend目錄下執行
            self.base_dir = current_dir
            self.crawler_dir = current_dir / "crawler"
            self.backup_dir = current_dir / "backups"
        else:
            # 在專案根目錄下執行
            self.base_dir = Path(base_dir)
            self.crawler_dir = self.base_dir / "crawler"
            self.backup_dir = self.base_dir / "backups"
        
        # 備份目錄結構
        self.history_dir = self.backup_dir / "CRAWLER_HISTORY"
        self.data_history_dir = self.history_dir / "data_history"
        self.href_history_dir = self.history_dir / "href_history"
        self.processed_history_dir = self.history_dir / "processed_history"
        self.temp_history_dir = self.history_dir / "temp_history"
        self.fb_history_dir = self.history_dir / "fb_data_history"
        
        # 原始資料目錄
        self.original_data_dir = self.crawler_dir / "data"
        self.original_href_dir = self.crawler_dir / "href"
        self.original_processed_dir = self.crawler_dir / "processed"
        self.original_fb_dir = self.crawler_dir / "fb_data"
        
        print(f"🔍 備份復原工具初始化:")
        print(f"  - 當前目錄: {current_dir}")
        print(f"  - 基礎目錄: {self.base_dir}")
        print(f"  - 爬蟲目錄: {self.crawler_dir}")
        print(f"  - 備份目錄: {self.backup_dir}")
        
        self._ensure_directories()
    
    def _ensure_directories(self):
        """確保所有必要的目錄存在"""
        directories = [
            self.crawler_dir,
            self.original_data_dir,
            self.original_href_dir,
            self.original_processed_dir,
            self.original_fb_dir
        ]
        
        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)
            print(f"✅ 確保目錄存在: {directory}")
    
    def list_available_backups(self, data_type: str = "all"):
        """
        列出可用的備份檔案
        
        Args:
            data_type: 資料類型 (data, href, processed, fb_data, all)
        """
        print(f"📋 列出 {data_type} 類型的可用備份:")
        
        if data_type in ["all", "data"]:
            print("\n📁 Data 備份:")
            self._list_backup_files(self.data_history_dir, "data")
        
        if data_type in ["all", "href"]:
            print("\n📁 Href 備份:")
            self._list_backup_files(self.href_history_dir, "href")
        
        if data_type in ["all", "processed"]:
            print("\n📁 Processed 備份:")
            self._list_backup_files(self.processed_history_dir, "processed")
        
        if data_type in ["all", "fb_data"]:
            print("\n📁 FB Data 備份:")
            self._list_backup_files(self.fb_history_dir, "fb_data")
    
    def _list_backup_files(self, history_dir: Path, data_type: str):
        """列出指定目錄的備份檔案"""
        if not history_dir.exists():
            print(f"  ❌ {data_type} 備份目錄不存在")
            return
        
        backup_files = list(history_dir.glob("*"))
        if not backup_files:
            print(f"  📁 無 {data_type} 備份檔案")
            return
        
        # 按修改時間排序
        backup_files.sort(key=lambda x: x.stat().st_mtime, reverse=True)
        
        for backup_file in backup_files[:20]:  # 只顯示前20個
            if backup_file.is_file():
                file_time = datetime.datetime.fromtimestamp(backup_file.stat().st_mtime)
                print(f"  📄 {backup_file.name} ({file_time.strftime('%Y-%m-%d %H:%M:%S')})")
        
        if len(backup_files) > 20:
            print(f"  ... 還有 {len(backup_files) - 20} 個檔案")
    
    def restore_backup(self, platform: str, date: str, data_type: str, legislator_name: Optional[str] = None, cleanup_backup: bool = True):
        """
        復原備份檔案
        
        Args:
            platform: 平台名稱 (ptt, youtube, facebook, threads, 等)
            date: 日期 (格式: 20250823)
            data_type: 資料類型 (data, href, processed, fb_data)
            legislator_name: 立委姓名 (可選，用於精確匹配)
            cleanup_backup: 是否復原後清除備份檔案
        """
        print(f"🔄 開始復原備份: 平台={platform}, 日期={date}, 類型={data_type}")
        
        restored_files = []
        
        if data_type == "data":
            restored_files = self._restore_data_backup(platform, date, legislator_name)
        elif data_type == "href":
            restored_files = self._restore_href_backup(platform, date, legislator_name)
        elif data_type == "processed":
            restored_files = self._restore_processed_backup(date, legislator_name)
        elif data_type == "fb_data":
            restored_files = self._restore_fb_data_backup(date, legislator_name)
        else:
            print(f"❌ 不支援的資料類型: {data_type}")
            return
        
        # 復原完成後，清除備份檔案
        if cleanup_backup and restored_files:
            print(f"\n🧹 復原完成，開始清理備份檔案...")
            self._cleanup_restored_backups(restored_files)
            print(f"✅ 備份檔案清理完成！")
    
    def _restore_data_backup(self, platform: str, date: str, legislator_name: Optional[str] = None):
        """復原 data 備份"""
        backup_pattern = f"{platform}_{date}_*.json"
        backup_files = list(self.data_history_dir.glob(backup_pattern))
        
        if not backup_files:
            print(f"❌ 未找到 {platform} 平台 {date} 日期的 data 備份")
            return []
        
        restored_files = []
        
        for backup_file in backup_files:
            # 從備份檔案名提取立委姓名
            filename = backup_file.name
            if legislator_name:
                if legislator_name not in filename:
                    continue
            
            # 提取立委姓名 (去掉平台和日期前綴)
            parts = filename.split("_")
            if len(parts) >= 3:
                legislator_name_from_file = parts[2].replace(".json", "")
                
                # 創建目標目錄
                target_dir = self.original_data_dir / platform
                target_dir.mkdir(parents=True, exist_ok=True)
                
                # 復原檔案
                target_file = target_dir / f"{legislator_name_from_file}.json"
                try:
                    shutil.copy2(backup_file, target_file)
                    print(f"✅ 復原 data: {backup_file.name} → {target_file}")
                    restored_files.append(backup_file)
                except Exception as e:
                    print(f"❌ 復原失敗: {e}")
        
        return restored_files
    
    def _restore_href_backup(self, platform: str, date: str, legislator_name: Optional[str] = None):
        """復原 href 備份"""
        backup_pattern = f"{platform}_{date}_*.json"
        backup_files = list(self.href_history_dir.glob(backup_pattern))
        
        if not backup_files:
            print(f"❌ 未找到 {platform} 平台 {date} 日期的 href 備份")
            return []
        
        restored_files = []
        
        for backup_file in backup_files:
            # 從備份檔案名提取立委姓名
            filename = backup_file.name
            if legislator_name:
                if legislator_name not in filename:
                    continue
            
            # 提取立委姓名 (去掉平台和日期前綴)
            parts = filename.split("_")
            if len(parts) >= 3:
                legislator_name_from_file = parts[2].replace(".json", "")
                
                # 創建目標目錄
                target_dir = self.original_href_dir / platform
                target_dir.mkdir(parents=True, exist_ok=True)
                
                # 復原檔案
                target_file = target_dir / f"{legislator_name_from_file}.json"
                try:
                    shutil.copy2(backup_file, target_file)
                    print(f"✅ 復原 href: {backup_file.name} → {target_file}")
                    restored_files.append(backup_file)
                except Exception as e:
                    print(f"❌ 復原失敗: {e}")
        
        return restored_files
    
    def _restore_processed_backup(self, date: str, legislator_name: Optional[str] = None):
        """復原 processed 備份"""
        backup_pattern = f"*_{date}_*.json"
        backup_files = list(self.processed_history_dir.glob(backup_pattern))
        
        if not backup_files:
            print(f"❌ 未找到 {date} 日期的 processed 備份")
            return []
        
        restored_files = []
        
        for backup_file in backup_files:
            filename = backup_file.name
            if legislator_name:
                if legislator_name not in filename:
                    continue
            
            # 提取資料類型和立委姓名
            parts = filename.split("_")
            if len(parts) >= 3:
                data_type = parts[0]  # alldata, user_data, final_data
                legislator_name_from_file = parts[2].replace(".json", "")
                
                # 創建目標目錄
                target_dir = self.original_processed_dir / data_type
                target_dir.mkdir(parents=True, exist_ok=True)
                
                # 復原檔案
                target_file = target_dir / f"{legislator_name_from_file}.json"
                try:
                    shutil.copy2(backup_file, target_file)
                    print(f"✅ 復原 processed: {backup_file.name} → {target_file}")
                    restored_files.append(backup_file)
                except Exception as e:
                    print(f"❌ 復原失敗: {e}")
        
        return restored_files
    
    def _restore_fb_data_backup(self, date: str, legislator_name: Optional[str] = None):
        """復原 fb_data 備份"""
        backup_pattern = f"*_{date}_*.json"
        backup_files = list(self.fb_history_dir.glob(backup_pattern))
        
        if not backup_files:
            print(f"❌ 未找到 {date} 日期的 fb_data 備份")
            return []
        
        restored_files = []
        
        for backup_file in backup_files:
            filename = backup_file.name
            if legislator_name:
                if legislator_name not in filename:
                    continue
            
            # 提取立委姓名和檔案類型
            parts = filename.split("_")
            if len(parts) >= 4:
                legislator_name_from_file = parts[0]
                file_type = "_".join(parts[3:])  # 使用者分析.json 或 使用者分析_log.txt
                
                # 復原檔案
                target_file = self.original_fb_dir / f"{legislator_name_from_file}_{file_type}"
                try:
                    shutil.copy2(backup_file, target_file)
                    print(f"✅ 復原 fb_data: {backup_file.name} → {target_file}")
                    restored_files.append(backup_file)
                except Exception as e:
                    print(f"❌ 復原失敗: {e}")
        
        return restored_files
    
    def _cleanup_restored_backups(self, restored_files: list[Path]):
        """
        清理已復原的備份檔案
        
        Args:
            restored_files: 已復原的備份檔案列表
        """
        if not restored_files:
            return
        
        print(f"🧹 清理 {len(restored_files)} 個已復原的備份檔案...")
        
        for backup_file in restored_files:
            try:
                if backup_file.exists():
                    backup_file.unlink()
                    print(f"  🗑️ 刪除備份檔案: {backup_file.name}")
                else:
                    print(f"  ⚠️ 備份檔案不存在: {backup_file.name}")
            except Exception as e:
                print(f"  ❌ 刪除備份檔案失敗: {backup_file.name} - {e}")
        
        print(f"✅ 備份檔案清理完成！")

def main():
    """主函數 - 互動式復原工具"""
    restorer = BackupRestorer()
    
    print("\n" + "="*50)
    print("🔧 備份復原工具")
    print("="*50)
    
    while True:
        print("\n📋 可用操作:")
        print("1. 列出可用備份")
        print("2. 復原備份")
        print("3. 退出")
        
        choice = input("\n請選擇操作 (1-3): ").strip()
        
        if choice == "1":
            print("\n📁 備份類型:")
            print("1. data - 平台資料")
            print("2. href - 連結資料")
            print("3. processed - 處理後資料")
            print("4. fb_data - Facebook資料")
            print("5. all - 所有類型")
            
            type_choice = input("請選擇備份類型 (1-5): ").strip()
            type_map = {"1": "data", "2": "href", "3": "processed", "4": "fb_data", "5": "all"}
            
            if type_choice in type_map:
                restorer.list_available_backups(type_map[type_choice])
            else:
                print("❌ 無效選擇")
        
        elif choice == "2":
            print("\n🔄 復原備份")
            
            # 輸入平台
            platform = input("平台名稱 (ptt/youtube/facebook/threads 等): ").strip()
            if not platform:
                print("❌ 平台名稱不能為空")
                continue
            
            # 輸入日期
            date = input("日期 (格式: 20250823): ").strip()
            if not date or len(date) != 8:
                print("❌ 日期格式錯誤，應為8位數字")
                continue
            
            # 輸入資料類型
            print("\n資料類型:")
            print("1. data - 平台資料")
            print("2. href - 連結資料")
            print("3. processed - 處理後資料")
            print("4. fb_data - Facebook資料")
            
            type_choice = input("請選擇資料類型 (1-4): ").strip()
            type_map = {"1": "data", "2": "href", "3": "processed", "4": "fb_data"}
            
            if type_choice not in type_map:
                print("❌ 無效選擇")
                continue
            
            data_type = type_map[type_choice]
            
            # 輸入立委姓名 (可選)
            legislator_name = input("立委姓名 (可選，直接按Enter跳過): ").strip()
            if not legislator_name:
                legislator_name = None
            
            # 選擇是否清理備份檔案
            cleanup_choice = input("復原後是否清理備份檔案？(y/n，預設y): ").strip().lower()
            cleanup_backup = cleanup_choice != 'n'
            
            # 執行復原
            try:
                restorer.restore_backup(platform, date, data_type, legislator_name, cleanup_backup)
                print("✅ 復原完成！")
            except Exception as e:
                print(f"❌ 復原失敗: {e}")
        
        elif choice == "3":
            print("👋 再見！")
            break
        
        else:
            print("❌ 無效選擇，請重新輸入")

if __name__ == "__main__":
    main()
