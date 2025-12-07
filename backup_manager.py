import os
import shutil
import json
import datetime
from pathlib import Path
from typing import Dict, List, Set, Optional
import logging

class BackupManager:
    """
    備份管理器：負責在抓取前備份現有資料到歷史記錄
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
            self.original_temp_dir = current_dir / "temp"
        else:
            # 在專案根目錄下執行
            self.base_dir = Path(base_dir)
            self.crawler_dir = self.base_dir / "crawler"
            self.backup_dir = self.base_dir / "backups"
            self.original_temp_dir = self.base_dir / "temp"
        
        # 簡化備份目錄結構
        self.data_history_dir = self.backup_dir / "data"
        self.href_history_dir = self.backup_dir / "href"
        self.processed_history_dir = self.backup_dir / "final_data"
        self.temp_history_dir = self.backup_dir / "temp"
        self.fb_history_dir = self.backup_dir / "fb_data"
        
        # 原始資料目錄
        self.original_data_dir = self.crawler_dir / "data"
        self.original_href_dir = self.crawler_dir / "href"
        self.original_processed_dir = self.crawler_dir / "processed"
        self.original_fb_dir = self.crawler_dir / "fb_data"
        
        
        self._ensure_directories()
        
    def _ensure_directories(self):
        """確保所有必要的目錄存在"""
        directories = [
            self.backup_dir,
            self.data_history_dir,
            self.href_history_dir,
            self.processed_history_dir,
            self.temp_history_dir,
            self.fb_history_dir
        ]
        
        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)

    def _get_timestamp_filename(self, legislator_name: str) -> str:
        """生成簡單檔案名：{立委}.json（不使用時間戳）"""
        return f"{legislator_name}.json"
    
    def _get_simple_filename(self, legislator_name: str) -> str:
        """生成簡單檔案名：{立委}.json（用於 JSON 和 URL 檔案）"""
        return f"{legislator_name}.json"
    
    def backup_all_legislators(self):
        """備份所有立委的資料"""

        # 獲取所有立委列表
        legislators = self._get_all_legislators()
        
        if not legislators:
            print("✅ 未找到任何立委資料，跳過備份步驟")
            return

        for legislator in legislators:
            try:
                backup_paths = self.backup_existing_data(legislator)
            except Exception as e:
                print(f"❌ {legislator} 備份失敗: {e}")
        
    
    def _get_all_legislators(self) -> List[str]:
        """獲取所有立委列表 - 支援新的資料夾結構"""
        legislators = set()
        
        # 快速檢查是否有任何數據
        has_data = False
        
        # 從data目錄獲取（支援新的target_type子資料夾結構）
        if self.original_data_dir.exists():
            for platform_dir in self.original_data_dir.iterdir():
                if platform_dir.is_dir():
                    platform_name = platform_dir.name
                    
                    # 檢查新的資料夾結構：platform/target_type/*.json
                    for target_type in ['legislator', 'politician', 'event']:
                        target_type_dir = platform_dir / target_type
                        if target_type_dir.exists():
                            json_files = list(target_type_dir.glob("*.json"))
                            if json_files:
                                has_data = True
                                for json_file in json_files:
                                    legislator_name = json_file.stem
                                    legislators.add(legislator_name)
                    
                    # 檢查舊的資料夾結構：platform/*.json
                    json_files = list(platform_dir.glob("*.json"))
                    if json_files:
                        has_data = True
                        for json_file in json_files:
                            legislator_name = json_file.stem
                            legislators.add(legislator_name)
        
        # 從href目錄獲取（支援新的target_type子資料夾結構）
        if self.original_href_dir.exists():
            for platform_dir in self.original_href_dir.iterdir():
                if platform_dir.is_dir():
                    platform_name = platform_dir.name
                    
                    # 檢查新的資料夾結構：platform/target_type/*.json
                    for target_type in ['legislator', 'politician', 'event']:
                        target_type_dir = platform_dir / target_type
                        if target_type_dir.exists():
                            json_files = list(target_type_dir.glob("*.json"))
                            if json_files:
                                has_data = True
                                for json_file in json_files:
                                    legislator_name = json_file.stem
                                    legislators.add(legislator_name)
                    
                    # 檢查舊的資料夾結構：platform/*.json
                    json_files = list(platform_dir.glob("*.json"))
                    if json_files:
                        has_data = True
                        for json_file in json_files:
                            legislator_name = json_file.stem
                            legislators.add(legislator_name)
        
        # 從processed目錄獲取（支援新的target_type子資料夾結構）
        if self.original_processed_dir.exists():
            for subdir in ["alldata", "user_data", "final_data"]:
                subdir_path = self.original_processed_dir / subdir
                if subdir_path.exists():
                    # 檢查新的資料夾結構：subdir/target_type/*.json
                    for target_type in ['legislator', 'politician', 'event']:
                        target_type_dir = subdir_path / target_type
                        if target_type_dir.exists():
                            json_files = list(target_type_dir.glob("*.json"))
                            if json_files:
                                has_data = True
                                for json_file in json_files:
                                    legislator_name = json_file.stem
                                    legislators.add(legislator_name)
                    
                    # 檢查舊的資料夾結構：subdir/*.json
                    json_files = list(subdir_path.glob("*.json"))
                    if json_files:
                        has_data = True
                        for json_file in json_files:
                            legislator_name = json_file.stem
                            legislators.add(legislator_name)
        
        # 從fb_data目錄獲取
        if self.original_fb_dir.exists():
            json_files = list(self.original_fb_dir.glob("*.json"))
            if json_files:
                has_data = True
                for json_file in json_files:
                    # 從檔案名中提取立委姓名（去掉_使用者分析等後綴）
                    filename = json_file.stem
                    if "_使用者分析" in filename:
                        legislator_name = filename.replace("_使用者分析", "")
                    elif "_使用者分析_log" in filename:
                        legislator_name = filename.replace("_使用者分析_log", "")
                    else:
                        legislator_name = filename
                    legislators.add(legislator_name)
        
        if not has_data:
            print("✅ 未發現任何現有資料，無需備份")
            return []
        
        legislators_list = list(legislators)
        return legislators_list
    
    def backup_data_and_final_data(self) -> Dict[str, str]:
        """
        備份 data 和 final_data 目錄的資料（支援新的資料夾結構）
        
        Returns:
            Dict: 備份的檔案路徑
        """
        backup_paths = {}
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        

        # 備份 data 目錄（支援新的target_type子資料夾結構）
        if self.original_data_dir.exists():
            data_backup_dir = self.data_history_dir / f"data_backup_{timestamp}"
            data_backup_dir.mkdir(parents=True, exist_ok=True)
            
            # 複製整個 data 目錄（包含新的target_type子資料夾）
            shutil.copytree(self.original_data_dir, data_backup_dir / "data")
            backup_paths['data'] = str(data_backup_dir)
            print(f"  ✅ data 目錄已備份到: {data_backup_dir}")

        # 備份 processed 目錄（包含alldata、final_data、user_data）
        if self.original_processed_dir.exists():
            processed_backup_dir = self.processed_history_dir / f"processed_backup_{timestamp}"
            processed_backup_dir.mkdir(parents=True, exist_ok=True)
            
            # 複製整個 processed 目錄（包含新的target_type子資料夾）
            shutil.copytree(self.original_processed_dir, processed_backup_dir / "processed")
            backup_paths['processed'] = str(processed_backup_dir)
            print(f"  ✅ processed 目錄已備份到: {processed_backup_dir}")
        
        return backup_paths

    def backup_existing_data(self, target_name: str, clear_urls: bool = True, force_clear_threads_urls: bool = False) -> Dict[str, str]:
        """
        備份現有資料到歷史記錄，並刪除原檔案（舊邏輯，保留向後兼容）
        
        Args:
            target_name: 目標名稱（立委或事件）
            clear_urls: 是否清理檔案（預設True，data目錄清理所有平台，href目錄排除PTT）
            force_clear_threads_urls: 是否強制清空 Threads URL 文件（預設False）
            
        Returns:
            Dict: 備份的檔案路徑
        """
        backup_paths = {}
        timestamp_filename = self._get_timestamp_filename(target_name)

        # 1. 備份 data 目錄 - 增量式備份
        backup_paths['data'] = self._backup_platform_data(
            self.original_data_dir, 
            self.data_history_dir, 
            target_name, 
            timestamp_filename
        )
        
        # 2. 備份 href 目錄 - 增量式備份
        backup_paths['href'] = self._backup_platform_data(
            self.original_href_dir, 
            self.href_history_dir, 
            target_name, 
            timestamp_filename
        )

        
        # 4. 備份 final_data - 增量式備份
        backup_paths['processed'] = self._backup_processed_data(
            target_name, 
            timestamp_filename
        )
        
        # 5. 備份 temp 目錄 - 增量式備份
        backup_paths['temp'] = self._backup_temp_data(
            target_name, 
            timestamp_filename
        )
        
        # 6. 備份完成後，刪除原檔案
        self.clear_existing_data(target_name, clear_urls, force_clear_threads_urls)
        

        return backup_paths
    
    def _backup_platform_data(self, source_dir: Path, target_dir: Path, 
                             target_name: str, timestamp_filename: str) -> str:
        """備份平台資料（data 和 href）- 支援新的資料夾結構"""
        backup_files = []
        
        # 🔥 修正：檢查 source_dir 是否存在
        if not source_dir.exists():
            print(f"  ⚠️ 源目錄不存在: {source_dir}，跳過備份")
            return "無資料"
        
        # 遍歷所有平台目錄
        for platform_dir in source_dir.iterdir():
            if platform_dir.is_dir():
                platform_name = platform_dir.name
                
                # 支援新的資料夾結構：platform/target_type/*.json
                target_file = None
                found_target_type = None
                for target_type in ['legislator', 'politician', 'event']:
                    target_type_dir = platform_dir / target_type
                    if target_type_dir.exists():
                        potential_file = target_type_dir / f"{target_name}.json"
                        if potential_file.exists():
                            target_file = potential_file
                            found_target_type = target_type
                            break
                
                # 如果新結構沒找到，嘗試舊結構
                if target_file is None:
                    target_file = platform_dir / f"{target_name}.json"
                    found_target_type = "legislator"  # 預設為legislator
                
                if target_file.exists():
                    # 創建備份檔案路徑（保持target_type結構：platform/target_type/legislator.json）
                    backup_platform_dir = target_dir / platform_name
                    if found_target_type:
                        backup_platform_dir = backup_platform_dir / found_target_type
                    backup_platform_dir.mkdir(parents=True, exist_ok=True)
                    backup_file = backup_platform_dir / f"{target_name}.json"
                    
                    try:
                        # 增量式備份：合併現有備份和新資料
                        self._incremental_backup_json(target_file, backup_file)
                        backup_files.append(str(backup_file))

                    except Exception as e:
                        print(f"  ❌ 備份 {platform_name}/{target_name}.json 失敗: {e}")
        
        return ", ".join(backup_files) if backup_files else "無資料"
    
    def _backup_processed_data(self, target_name: str, timestamp_filename: str) -> str:
        """備份處理後的資料（processed）- 支援新的資料夾結構"""
        backup_files = []
        
        # 備份 processed 資料（支援新的target_type子資料夾結構）
        processed_subdirs = ['alldata', 'final_data', 'user_data']
        
        for subdir in processed_subdirs:
            subdir_path = self.original_processed_dir / subdir
            if not subdir_path.exists():
                continue
                
            # 支援新的資料夾結構：subdir/target_type/*.json
            target_file = None
            for target_type in ['legislator', 'politician', 'event']:
                target_type_dir = subdir_path / target_type
                if target_type_dir.exists():
                    potential_file = target_type_dir / f"{target_name}.json"
                    if potential_file.exists():
                        target_file = potential_file
                        break
            
            # 如果新結構沒找到，嘗試舊結構
            if target_file is None:
                target_file = subdir_path / f"{target_name}.json"
            
            if target_file.exists():
                # 使用簡單檔案名，不使用時間戳
                backup_file = self.processed_history_dir / f"{target_name}_{subdir}.json"
                try:
                    # 直接複製，不使用增量式備份避免檔案名混亂
                    shutil.copy2(target_file, backup_file)
                    backup_files.append(str(backup_file))
                    print(f"  ✅ 備份 {subdir}/{target_name}.json 到 {backup_file.name}")
                except Exception as e:
                    print(f"  ❌ 備份 {subdir}/{target_name}.json 失敗: {e}")
        
        return ", ".join(backup_files) if backup_files else "無資料"
    
    def _incremental_backup_json(self, source_file: Path, backup_file: Path):
        """增量式備份JSON文件 - 智能合併現有備份和新資料"""
        try:
            # 讀取新資料
            with open(source_file, 'r', encoding='utf-8') as f:
                new_data = json.load(f)
            
            # 如果備份文件存在，讀取現有資料
            if backup_file.exists():
                with open(backup_file, 'r', encoding='utf-8') as f:
                    existing_data = json.load(f)
                
                # 智能合併資料
                merged_data = self._smart_merge_data(existing_data, new_data)
            else:
                # 備份文件不存在，直接使用新資料
                merged_data = new_data
            
            # 寫入合併後的資料
            with open(backup_file, 'w', encoding='utf-8') as f:
                json.dump(merged_data, f, ensure_ascii=False, indent=2)
                
        except Exception as e:
            print(f"  ❌ 增量式備份失敗: {e}")
            # 如果增量備份失敗，回退到簡單複製
            shutil.copy2(source_file, backup_file)
    
    def _smart_merge_data(self, existing_data, new_data):
        """智能合併資料 - 支援複雜階層結構"""
        if isinstance(new_data, dict) and isinstance(existing_data, dict):
            return self._merge_dicts(existing_data, new_data)
        elif isinstance(new_data, list) and isinstance(existing_data, list):
            return self._merge_lists(existing_data, new_data)
        else:
            # 類型不匹配，使用新資料
            return new_data
    
    def _merge_dicts(self, existing_dict, new_dict):
        """合併字典 - 遞歸處理嵌套結構"""
        merged = existing_dict.copy()
        
        for key, new_value in new_dict.items():
            if key in merged:
                existing_value = merged[key]
                
                if isinstance(new_value, dict) and isinstance(existing_value, dict):
                    # 遞歸合併嵌套字典
                    merged[key] = self._merge_dicts(existing_value, new_value)
                elif isinstance(new_value, list) and isinstance(existing_value, list):
                    # 特殊處理留言資料：直接合併並去重，不使用替換策略
                    if key == "留言資料":
                        # 對於留言資料，直接合併兩個列表並去重
                        merged[key] = self._merge_comment_lists(existing_value, new_value)
                    else:
                        # 其他列表使用一般合併策略
                        merged[key] = self._merge_lists(existing_value, new_value)
                else:
                    # 其他情況，使用新值
                    merged[key] = new_value
            else:
                # 新鍵，直接添加
                merged[key] = new_value
        
        return merged
    
    def _merge_lists(self, existing_list, new_list):
        """合併列表 - 智能去重和合併"""
        if not existing_list:
            return new_list
        if not new_list:
            return existing_list
        
        # 檢查第一個元素的結構來決定合併策略
        first_item = existing_list[0] if existing_list else new_list[0]
        
        if isinstance(first_item, dict):
            # 如果是字典列表，需要特殊處理
            return self._merge_dict_lists(existing_list, new_list)
        else:
            # 其他情況，簡單合併並去重
            merged_list = existing_list + new_list
            return self._deduplicate_simple_list(merged_list)
    
    def _merge_dict_lists(self, existing_list, new_list):
        """合併字典列表 - 支援複雜資料結構的合併"""
        # 創建一個字典來存儲合併後的結果，以唯一標識為鍵
        merged_dict = {}
        
        # 處理現有資料
        for item in existing_list:
            item_id = self._generate_item_id(item)
            merged_dict[item_id] = item
        
        # 處理新資料
        for item in new_list:
            item_id = self._generate_item_id(item)
            
            if item_id in merged_dict:
                # 如果項目已存在，需要合併內容
                existing_item = merged_dict[item_id]
                merged_item = self._merge_dicts(existing_item, item)
                merged_dict[item_id] = merged_item
            else:
                # 新項目，直接添加
                merged_dict[item_id] = item
        
        # 返回合併後的列表
        return list(merged_dict.values())
    def _merge_comment_lists(self, existing_comments, new_comments):
        """合併留言列表 - 專門處理留言資料的合併"""
        # 直接合併兩個留言列表
        all_comments = existing_comments + new_comments
        
        # 使用留言專用的去重策略
        return self._deduplicate_comment_list(all_comments)
    
    def _deduplicate_comment_list(self, comment_list):
        """留言列表去重 - 根據留言特徵去重"""
        seen = set()
        unique_comments = []
        
        for comment in comment_list:
            # 為留言生成唯一標識
            comment_id = self._generate_comment_id(comment)
            
            if comment_id not in seen:
                seen.add(comment_id)
                unique_comments.append(comment)
        
        return unique_comments
    
    def _generate_comment_id(self, comment):
        """為留言生成唯一標識"""
        if "主留言" in comment:
            main_comment = comment["主留言"]
            # 使用用戶名 + 留言內容 + 留言時間作為唯一標識
            user_name = main_comment.get("用戶名", "")
            content = main_comment.get("留言內容", "")
            time = main_comment.get("留言時間", "")
            
            # 處理回覆留言
            replies = comment.get("回覆", [])
            reply_ids = []
            for reply in replies:
                if isinstance(reply, dict) and "用戶名" in reply:
                    reply_id = f"{reply.get('用戶名', '')}:{reply.get('留言內容', '')}:{reply.get('留言時間', '')}"
                    reply_ids.append(reply_id)
            
            # 組合主留言和回覆的唯一標識
            reply_str = "|".join(sorted(reply_ids)) if reply_ids else ""
            return f"main:{user_name}:{content}:{time}|replies:{reply_str}"
        else:
            # 如果沒有主留言結構，使用整個留言的字符串表示
            return f"comment:{json.dumps(comment, sort_keys=True, ensure_ascii=False)}"
    
    def _deduplicate_dict_list(self, dict_list):
        """字典列表去重 - 根據內容特徵去重"""
        seen = set()
        unique_list = []
        
        for item in dict_list:
            # 為不同類型的資料生成唯一標識
            item_id = self._generate_item_id(item)
            
            if item_id not in seen:
                seen.add(item_id)
                unique_list.append(item)
        
        return unique_list
    
    def _generate_item_id(self, item):
        """為資料項目生成唯一標識"""
        if isinstance(item, dict):
            # 根據資料結構生成唯一ID
            if "影片網址" in item:
                # YouTube 影片資料：以影片網址為唯一標識
                return f"video:{item.get('影片網址', '')}"
            elif "主留言" in item:
                # 留言資料：以用戶名+留言內容+時間為唯一標識
                main_comment = item.get("主留言", {})
                return f"comment:{main_comment.get('用戶名', '')}:{main_comment.get('留言內容', '')}:{main_comment.get('留言時間', '')}"
            elif "貼文網址" in item:
                # Threads/Facebook 貼文：以貼文網址為唯一標識
                return f"post:{item.get('貼文網址', '')}"
            elif "文章網址" in item:
                # PTT 文章：以文章網址為唯一標識
                return f"article:{item.get('文章網址', '')}"
            else:
                # 其他字典：使用所有鍵值對的組合
                return f"dict:{json.dumps(item, sort_keys=True, ensure_ascii=False)}"
        else:
            # 非字典：使用字符串表示
            return f"other:{json.dumps(item, sort_keys=True, ensure_ascii=False)}"
    
    def _deduplicate_simple_list(self, simple_list):
        """簡單列表去重"""
        seen = set()
        unique_list = []
        
        for item in simple_list:
            item_str = json.dumps(item, sort_keys=True, ensure_ascii=False)
            if item_str not in seen:
                seen.add(item_str)
                unique_list.append(item)
        
        return unique_list
    
    def _incremental_backup_directory(self, source_dir: Path, backup_dir: Path):
        """增量式備份目錄 - 合併目錄內容"""
        try:
            # 確保備份目錄存在
            backup_dir.mkdir(parents=True, exist_ok=True)
            
            # 遍歷源目錄中的所有文件
            for item in source_dir.iterdir():
                if item.is_file():
                    # 如果是JSON文件，使用增量式備份
                    if item.suffix == '.json':
                        backup_file = backup_dir / item.name
                        self._incremental_backup_json(item, backup_file)
                    else:
                        # 其他文件直接複製
                        backup_file = backup_dir / item.name
                        shutil.copy2(item, backup_file)
                elif item.is_dir():
                    # 如果是子目錄，遞歸處理
                    backup_subdir = backup_dir / item.name
                    self._incremental_backup_directory(item, backup_subdir)
                    
        except Exception as e:
            print(f"  ❌ 目錄增量式備份失敗: {e}")
            # 如果增量備份失敗，回退到簡單複製
            if backup_dir.exists():
                shutil.rmtree(backup_dir)
            shutil.copytree(source_dir, backup_dir)
    
    def _backup_temp_data(self, target_name: str, timestamp_filename: str) -> str:
        """備份temp目錄資料 - 增量式備份"""
        backup_files = []
        
        if not self.original_temp_dir.exists():
            return "temp目錄不存在"
        
        # 備份立委的temp子目錄
        safe_name = target_name.replace(" ", "_")
        temp_legislator_dir = self.original_temp_dir / safe_name
        
        if temp_legislator_dir.exists():
            # 創建備份目錄（使用簡單檔案名，增量式備份）
            backup_legislator_dir = self.temp_history_dir / f"{safe_name}"
            
            try:
                # 增量式備份：合併目錄內容
                self._incremental_backup_directory(temp_legislator_dir, backup_legislator_dir)
                backup_files.append(str(backup_legislator_dir))

            except Exception as e:
                print(f"  ❌ 備份 temp/{safe_name}/ 失敗: {e}")
        
        return ", ".join(backup_files) if backup_files else "無temp資料"

    def _backup_fb_data(self, target_name: str, timestamp_filename: str) -> str:
        """備份fb_data目錄資料 - 增量式備份"""
        backup_files = []
        
        if not self.original_fb_dir.exists():
            return "fb_data目錄不存在"
        
        # 備份立委的fb_data檔案
        backup_files_found = []
        
        # 查找所有相關的檔案
        for pattern in [f"{target_name}_使用者分析.json", f"{target_name}_使用者分析_log.txt"]:
            file_path = self.original_fb_dir / pattern
            if file_path.exists():
                # 創建備份檔案路徑（使用簡單檔案名，增量式備份）
                backup_file = self.fb_history_dir / f"{target_name}_{pattern}"
                
                try:
                    # 增量式備份：合併現有備份和新資料
                    if pattern.endswith('.json'):
                        self._incremental_backup_json(file_path, backup_file)
                    else:
                        # 對於txt文件，使用簡單複製
                        shutil.copy2(file_path, backup_file)
                    backup_files_found.append(str(backup_file))

                except Exception as e:
                    print(f"  ❌ 備份 fb_data/{pattern} 失敗: {e}")
        
        return ", ".join(backup_files_found) if backup_files_found else "無fb_data資料"
        
    
    def clear_existing_data(self, target_name: str, clear_urls: bool = True, force_clear_threads_urls: bool = False):
        """
        清理現有資料（備份後執行）
        
        Args:
            target_name: 目標名稱（立委或事件）
            clear_urls: 是否清理檔案（預設True，data目錄清理所有平台，href目錄排除PTT）
            force_clear_threads_urls: 是否強制清空 Threads URL 文件（預設False，保留用於兩階段流程）
        """

        # 保存參數供內部方法使用
        self._force_clear_threads_urls = force_clear_threads_urls
        
        # 清理 data 目錄（爬取資料：增量備份後刪除所有平台）
        if clear_urls:
            self._clear_platform_data(self.original_data_dir, target_name)
        else:
            print(f"  📁 跳過爬取資料檔案清理（保持累積）")
        
        # 清理 href 目錄（URL資料：增量備份後刪除，但PTT除外）
        if clear_urls:
            self._clear_platform_data(self.original_href_dir, target_name)
        else:
            print(f"  📁 跳過URL檔案清理（保持累積）")
        
        # 清除臨時參數
        if hasattr(self, '_force_clear_threads_urls'):
            delattr(self, '_force_clear_threads_urls')
        
        # 清理 processed 目錄
        self._clear_processed_data(target_name)
        
        # 清理 temp 目錄
        self._clear_temp_data(target_name)
        


    
    def _clear_platform_data(self, source_dir: Path, target_name: str):
        """清理平台資料 - 支援新的資料夾結構"""
        for platform_dir in source_dir.iterdir():
            if platform_dir.is_dir():
                platform_name = platform_dir.name
                
                # 支援新的資料夾結構：platform/target_type/*.json
                target_file = None
                for target_type in ['legislator', 'politician', 'event']:
                    target_type_dir = platform_dir / target_type
                    if target_type_dir.exists():
                        potential_file = target_type_dir / f"{target_name}.json"
                        if potential_file.exists():
                            target_file = potential_file
                            break
                
                # 如果新結構沒找到，嘗試舊結構
                if target_file is None:
                    target_file = platform_dir / f"{target_name}.json"
                
                if target_file.exists():
                    # 檢查是否為href目錄（URL資料）
                    if source_dir.name == "href":
                        # URL資料：增量備份後刪除原始檔案
                        # 從外層調用獲取 force_clear_threads_urls 參數
                        force_clear = getattr(self, '_force_clear_threads_urls', False)
                        self._clear_url_file(target_file, platform_name, target_name, force_clear)
                    # 檢查是否為data目錄（爬取資料）
                    elif source_dir.name == "data":
                        # 爬取資料：增量備份後刪除原始檔案
                        self._clear_data_file(target_file, platform_name, target_name)
                    else:
                        # 其他資料：保持累積，不刪除原檔案
                        print(f"  📁 保持累積: {platform_name}/{target_name}.json")
                        continue
    
    def _clear_url_file(self, target_file: Path, platform_name: str, target_name: str, force_clear_threads: bool = False):
        """清理URL檔案"""
        try:
            # 檢查是否為PTT平台，PTT不刪除
            if self._is_ptt_platform(platform_name):
                return
            
            # 🔥 Threads 平台：根據參數決定是否保留 URL 文件
            # 階段 1A 收集 URL，階段 1B 需要讀取 URL 文件
            # 但如果 force_clear_threads=True，則清空 URL（用於重新抓取不同資料）
            if platform_name.lower() == "threads":
                if force_clear_threads:
                    print(f"  🗑️ 強制清空 Threads URL 檔案: {platform_name}/{target_name}.json（重新抓取）")
                    # 繼續執行刪除
                else:
                    print(f"  📋 保留 Threads URL 檔案: {platform_name}/{target_name}.json（兩階段流程需要）")
                    return
            
            # 檢查檔案大小，避免刪除重要資料
            file_size = target_file.stat().st_size
            if file_size == 0:
                print(f"  ⚠️ 跳過空檔案: {platform_name}/{target_name}.json")
                return
            
            # 刪除URL檔案（其他平台）
            target_file.unlink()
            print(f"  🗑️ 已刪除URL檔案: {platform_name}/{target_name}.json (大小: {file_size} bytes)")
            
        except Exception as e:
            print(f"  ❌ 刪除URL檔案失敗: {platform_name}/{target_name}.json - {e}")
    
    def _clear_data_file(self, target_file: Path, platform_name: str, target_name: str):
        """清理爬取資料檔案"""
        try:
            # 檢查檔案大小，避免刪除重要資料
            file_size = target_file.stat().st_size
            if file_size == 0:
                print(f"  ⚠️ 跳過空檔案: {platform_name}/{target_name}.json")
                return
            
            # 刪除資料檔案（所有平台都刪除）
            target_file.unlink()
            print(f"  🗑️ 已刪除資料檔案: {platform_name}/{target_name}.json (大小: {file_size} bytes)")
            
        except Exception as e:
            print(f"  ❌ 刪除資料檔案失敗: {platform_name}/{target_name}.json - {e}")
    
    def _is_ptt_platform(self, platform_name: str) -> bool:
        """檢查是否為PTT平台"""
        ptt_identifiers = ["ptt", "ptt_crawler", "ptt_crawler_data"]
        return platform_name.lower() in ptt_identifiers
    
    def _clear_processed_data(self, target_name: str):
        """清理處理後的資料 - 支援新的資料夾結構"""
        processed_subdirs = ["alldata", "user_data", "final_data"]
        
        for subdir in processed_subdirs:
            subdir_path = self.original_processed_dir / subdir
            if not subdir_path.exists():
                continue
                
            # 支援新的資料夾結構：subdir/target_type/*.json
            target_file = None
            for target_type in ['legislator', 'politician', 'event']:
                target_type_dir = subdir_path / target_type
                if target_type_dir.exists():
                    potential_file = target_type_dir / f"{target_name}.json"
                    if potential_file.exists():
                        target_file = potential_file
                        break
            
            # 如果新結構沒找到，嘗試舊結構
            if target_file is None:
                target_file = subdir_path / f"{target_name}.json"
            
            if target_file.exists():
                try:
                    target_file.unlink()
                    print(f"  🗑️ 已刪除處理資料: {target_file}")
                except Exception as e:
                    print(f"  ❌ 刪除處理資料失敗: {target_file} - {e}")
    
    def _clear_temp_data(self, target_name: str):
        """清理temp目錄資料"""
        safe_name = target_name.replace(" ", "_")
        temp_legislator_dir = self.original_temp_dir / safe_name
        
        if temp_legislator_dir.exists():
            try:
                import shutil
                shutil.rmtree(temp_legislator_dir)
            except Exception as e:
                pass
    
    def _clear_fb_data(self, target_name: str):
        """清理fb_data目錄資料"""
        # 清理立委的fb_data檔案
        files_deleted = 0
        
        # 查找所有相關的檔案
        for pattern in [f"{target_name}_使用者分析.json", f"{target_name}_使用者分析_log.txt"]:
            file_path = self.original_fb_dir / pattern
            if file_path.exists():
                try:
                    file_path.unlink()
                    files_deleted += 1
                except Exception as e:
                    print(f"  ❌ 刪除 fb_data/{pattern} 失敗: {e}")
        
        if files_deleted == 0:
            print(f"  📁 未找到 fb_data 中的 {target_name} 相關檔案")
    def get_processed_user_ids(self, target_name: str) -> Dict[str, Dict]:
        """
        獲取已處理的用戶ID和最新分析時間，用於增量更新
        
        Args:
            target_name: 目標名稱（立委或事件）
            
        Returns:
            Dict: {用戶ID: {'last_analysis_time': '2025-07-20', 'comment_count': 5}}
        """
        user_info = {}
        
        # 從歷史記錄中讀取所有已處理的用戶ID
        for backup_file in self.processed_history_dir.glob(f"*_{target_name}.json"):
            try:
                with open(backup_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    
                # 提取用戶ID和最新分析時間
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict):
                            # 嘗試不同的用戶ID欄位
                            user_id = (item.get('用戶ID') or 
                                     item.get('user_id') or 
                                     item.get('username') or 
                                     item.get('用戶名') or
                                     item.get('id') or
                                     item.get('user_name'))
                            
                            if user_id:
                                user_id = str(user_id)
                                # 獲取最新分析時間
                                last_analysis_time = item.get('最新分析時間') or item.get('last_analysis_time')
                                comment_count = item.get('留言數量') or item.get('comment_count', 0)
                                
                                if user_id not in user_info:
                                    user_info[user_id] = {
                                        'last_analysis_time': last_analysis_time,
                                        'comment_count': comment_count,
                                        'last_backup_file': backup_file.name
                                    }
                                else:
                                    # 如果有多個備份，取最新的
                                    current_file_time = backup_file.stat().st_mtime
                                    existing_file_time = Path(self.processed_history_dir / user_info[user_id]['last_backup_file']).stat().st_mtime
                                    
                                    if current_file_time > existing_file_time:
                                        user_info[user_id] = {
                                            'last_analysis_time': last_analysis_time,
                                            'comment_count': comment_count,
                                            'last_backup_file': backup_file.name
                                        }
                    
            except Exception as e:
                print(f"  ⚠️ 讀取備份檔案 {backup_file.name} 失敗: {e}")
        
        print(f"📋 找到 {len(user_info)} 個已處理的用戶ID")
        return user_info
    
    def get_latest_processed_data(self, target_name: str) -> Optional[Dict]:
        """
        獲取最新的處理後資料，用於增量更新
        
        Args:
            target_name: 目標名稱（立委或事件）
            
        Returns:
            Optional[Dict]: 最新的處理後資料
        """
        # 找到最新的備份檔案
        backup_files = list(self.processed_history_dir.glob(f"*_{target_name}.json"))
        if not backup_files:
            return None
        
        # 按修改時間排序，取最新的
        latest_file = max(backup_files, key=lambda x: x.stat().st_mtime)
        
        try:
            with open(latest_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            print(f"📄 讀取最新備份資料: {latest_file.name}")
            return data
        except Exception as e:
            print(f"❌ 讀取最新備份資料失敗: {e}")
            return None
    
    def cleanup_old_backups(self, days_to_keep: int = 30):
        """
        清理舊的備份檔案
        
        Args:
            days_to_keep: 保留天數
        """
        cutoff_date = datetime.datetime.now() - datetime.timedelta(days=days_to_keep)
        deleted_count = 0
        
        for history_dir in [self.data_history_dir, self.href_history_dir, self.processed_history_dir]:
            for backup_file in history_dir.iterdir():
                if backup_file.is_file():
                    file_time = datetime.datetime.fromtimestamp(backup_file.stat().st_mtime)
                    if file_time < cutoff_date:
                        try:
                            backup_file.unlink()
                            deleted_count += 1
                            print(f"🗑️ 刪除舊備份: {backup_file.name}")
                        except Exception as e:
                            print(f"❌ 刪除舊備份失敗: {backup_file.name} - {e}")
        
        print(f"✅ 清理完成，刪除了 {deleted_count} 個舊備份檔案")
    
    def cleanup_messy_filenames(self):
        """
        清理混亂的檔案名稱，重新組織 final_data 目錄
        """
        print("🧹 開始清理混亂的檔案名稱...")
        
        # 收集所有需要重新命名的檔案
        files_to_rename = []
        
        for backup_file in self.processed_history_dir.glob("*.json"):
            filename = backup_file.name
            
            # 檢查是否有重複的後綴（如 _alldata_alldata.json）
            if "_alldata_alldata" in filename or "_final_data_final_data" in filename or "_使用者分析_final_data" in filename:
                files_to_rename.append(backup_file)
        
        if not files_to_rename:
            print("✅ 沒有發現需要清理的混亂檔案名稱")
            return
        
        print(f"📋 發現 {len(files_to_rename)} 個需要清理的檔案")
        
        # 重新命名檔案
        renamed_count = 0
        for old_file in files_to_rename:
            try:
                # 提取基本名稱（去掉重複的後綴）
                filename = old_file.name
                
                # 處理各種重複後綴的情況
                if "_alldata_alldata" in filename:
                    new_filename = filename.replace("_alldata_alldata", "_alldata")
                elif "_final_data_final_data" in filename:
                    new_filename = filename.replace("_final_data_final_data", "_final_data")
                elif "_使用者分析_final_data" in filename:
                    new_filename = filename.replace("_使用者分析_final_data", "_使用者分析")
                else:
                    continue
                
                new_file = old_file.parent / new_filename
                
                # 如果新檔案名已存在，添加時間戳
                if new_file.exists():
                    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                    name_parts = new_filename.rsplit('.', 1)
                    new_filename = f"{name_parts[0]}_{timestamp}.{name_parts[1]}"
                    new_file = old_file.parent / new_filename
                
                # 重新命名
                old_file.rename(new_file)
                print(f"  ✅ {old_file.name} -> {new_file.name}")
                renamed_count += 1
                
            except Exception as e:
                print(f"  ❌ 重新命名失敗 {old_file.name}: {e}")
        
        print(f"✅ 清理完成，重新命名了 {renamed_count} 個檔案")

# 使用範例
if __name__ == "__main__":
    backup_manager = BackupManager()
    
    # 備份現有資料
    backup_paths = backup_manager.backup_existing_data("丁學忠")
    
    # 清理現有資料
    backup_manager.clear_existing_data("丁學忠")
    
    # 獲取已處理的用戶ID
    processed_users = backup_manager.get_processed_user_ids("丁學忠")
    
    # 清理舊備份
    backup_manager.cleanup_old_backups(30) 