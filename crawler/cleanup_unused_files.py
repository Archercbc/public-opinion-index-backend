#!/usr/bin/env python3
"""
清理未使用的爬蟲相關程式碼檔案
"""

import os
import shutil
import json
from datetime import datetime

class UnusedFilesCleaner:
    def __init__(self):
        self.base_dir = os.path.dirname(os.path.abspath(__file__))
        self.backend_dir = os.path.dirname(self.base_dir)
        self.backup_dir = os.path.join(self.backend_dir, 'backups', f'cleanup_{datetime.now().strftime("%Y%m%d_%H%M%S")}')
        
        # 核心檔案（需要保留）
        self.core_files = {
            # main.py 中引用的檔案
            'multi_platform_crawler.py',
            'user_data_processor.py', 
            'gemini_emo_user.py',
            'data_to_mongo_v2.py',
            'incremental_updater.py',
            
            # 爬蟲核心檔案
            'yt_crawler.py',
            'ptt_crawler.py', 
            'thread_crawler.py',
            'fb_crawler.py',
            'webdriver_pool.py',
            
            # 工具檔案
            'organize_directories.py',
            'test_pipeline_optimization.py',
            'optimization_summary.py',
            'cleanup_old_code.py',
            
            # 系統檔案
            '__init__.py',
            'README_NEW.md',
            'requirements.txt'
        }
        
        # 可能未使用的檔案（需要檢查）
        self.suspicious_files = {
            'get_all_recall.py': '立委罷免資料爬蟲（可能過時）',
            'get_government.info.py': '立法院資訊爬蟲（可能過時）',
            'monitor_href.py': 'href檔案監控腳本（測試用）',
            'parallel_crawler.py': '並行爬蟲（空檔案）',
            'api.json': 'API設定檔（可能過時）'
        }
        
        # backend 根目錄下可能未使用的檔案
        self.backend_suspicious_files = {
            'asseccerios.py.bak': '備份檔案',
            'check_data_count.py': '資料計數檢查（測試用）',
            'clean_and_upddate_legislators_data_local.py': '本地資料清理（可能過時）',
            'clean_mongo_datetime.py': 'MongoDB日期清理（一次性工具）',
            'cls_data_to_mongo.py': '舊版資料上傳工具',
            'direct_upload_to_railway.py': 'Railway部署工具（可能過時）',
            'ensure_indexes.py': 'MongoDB索引確保（一次性工具）',
            'rebuild_legislators.py': '立委資料重建（一次性工具）',
            'update_recall_status.py': '罷免狀態更新（可能過時）',
            'app.py': 'Flask應用（如果沒有使用）'
        }

    def backup_file(self, file_path, category):
        """備份檔案到備份目錄"""
        if not os.path.exists(self.backup_dir):
            os.makedirs(self.backup_dir, exist_ok=True)
            
        # 創建分類目錄
        category_dir = os.path.join(self.backup_dir, category)
        os.makedirs(category_dir, exist_ok=True)
        
        # 複製檔案
        filename = os.path.basename(file_path)
        backup_path = os.path.join(category_dir, filename)
        shutil.copy2(file_path, backup_path)
        return backup_path

    def check_file_references(self, filename):
        """檢查檔案是否在其他檔案中被引用"""
        references = []
        
        # 檢查的檔案類型
        check_patterns = ['*.py', '*.md', '*.txt', '*.json']
        
        for pattern in check_patterns:
            import glob
            for file_path in glob.glob(os.path.join(self.backend_dir, '**', pattern), recursive=True):
                if os.path.basename(file_path) == filename:
                    continue
                    
                try:
                    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                        content = f.read()
                        if filename.replace('.py', '') in content:
                            references.append(file_path)
                except:
                    continue
                    
        return references

    def analyze_files(self):
        """分析檔案使用情況"""
        print("🔍 分析檔案使用情況...")
        
        analysis_result = {
            'crawler_suspicious': {},
            'backend_suspicious': {},
            'log_files': [],
            'temp_files': []
        }
        
        # 分析 crawler 目錄
        crawler_dir = self.base_dir
        for filename, description in self.suspicious_files.items():
            file_path = os.path.join(crawler_dir, filename)
            if os.path.exists(file_path):
                references = self.check_file_references(filename)
                analysis_result['crawler_suspicious'][filename] = {
                    'path': file_path,
                    'description': description,
                    'references': references,
                    'size': os.path.getsize(file_path)
                }
        
        # 分析 backend 目錄  
        for filename, description in self.backend_suspicious_files.items():
            file_path = os.path.join(self.backend_dir, filename)
            if os.path.exists(file_path):
                references = self.check_file_references(filename)
                analysis_result['backend_suspicious'][filename] = {
                    'path': file_path,
                    'description': description,
                    'references': references,
                    'size': os.path.getsize(file_path)
                }
        
        # 查找 log 檔案
        import glob
        for log_file in glob.glob(os.path.join(self.backend_dir, '**', '*.log'), recursive=True):
            analysis_result['log_files'].append({
                'path': log_file,
                'size': os.path.getsize(log_file)
            })
            
        # 查找暫存檔案
        temp_patterns = ['*.tmp', '*.temp', '*~', '*.bak']
        for pattern in temp_patterns:
            for temp_file in glob.glob(os.path.join(self.backend_dir, '**', pattern), recursive=True):
                analysis_result['temp_files'].append({
                    'path': temp_file,
                    'size': os.path.getsize(temp_file)
                })
        
        return analysis_result

    def print_analysis_report(self, analysis_result):
        """打印分析報告"""
        print("\n" + "="*80)
        print("📊 檔案清理分析報告")
        print("="*80)
        
        # 可疑的 crawler 檔案
        if analysis_result['crawler_suspicious']:
            print("\n🔍 Crawler 目錄中可疑的檔案:")
            for filename, info in analysis_result['crawler_suspicious'].items():
                print(f"\n📄 {filename}")
                print(f"   描述: {info['description']}")
                print(f"   大小: {info['size']:,} bytes")
                if info['references']:
                    print(f"   引用: {len(info['references'])} 個檔案引用此檔案")
                    for ref in info['references'][:3]:  # 只顯示前3個
                        print(f"     - {os.path.relpath(ref, self.backend_dir)}")
                    if len(info['references']) > 3:
                        print(f"     - ... 和 {len(info['references'])-3} 個其他檔案")
                else:
                    print(f"   引用: ❌ 沒有發現引用")
        
        # 可疑的 backend 檔案
        if analysis_result['backend_suspicious']:
            print(f"\n🔍 Backend 目錄中可疑的檔案:")
            for filename, info in analysis_result['backend_suspicious'].items():
                print(f"\n📄 {filename}")
                print(f"   描述: {info['description']}")
                print(f"   大小: {info['size']:,} bytes")
                if info['references']:
                    print(f"   引用: {len(info['references'])} 個檔案引用此檔案")
                else:
                    print(f"   引用: ❌ 沒有發現引用")
        
        # Log 檔案
        if analysis_result['log_files']:
            print(f"\n📝 發現 {len(analysis_result['log_files'])} 個 Log 檔案:")
            total_log_size = sum(f['size'] for f in analysis_result['log_files'])
            print(f"   總大小: {total_log_size:,} bytes")
            for log_info in analysis_result['log_files'][:5]:  # 只顯示前5個
                rel_path = os.path.relpath(log_info['path'], self.backend_dir)
                print(f"   - {rel_path} ({log_info['size']:,} bytes)")
            if len(analysis_result['log_files']) > 5:
                print(f"   - ... 和 {len(analysis_result['log_files'])-5} 個其他 log 檔案")
        
        # 暫存檔案
        if analysis_result['temp_files']:
            print(f"\n🗑️ 發現 {len(analysis_result['temp_files'])} 個暫存檔案:")
            total_temp_size = sum(f['size'] for f in analysis_result['temp_files'])
            print(f"   總大小: {total_temp_size:,} bytes")

    def interactive_cleanup(self, analysis_result):
        """互動式清理"""
        print("\n" + "="*80)
        print("🧹 互動式檔案清理")
        print("="*80)
        
        files_to_remove = []
        
        # 處理可疑檔案
        all_suspicious = {}
        all_suspicious.update(analysis_result['crawler_suspicious'])
        all_suspicious.update(analysis_result['backend_suspicious'])
        
        for filename, info in all_suspicious.items():
            print(f"\n📄 {filename}")
            print(f"   描述: {info['description']}")
            print(f"   大小: {info['size']:,} bytes")
            print(f"   引用: {'有' if info['references'] else '無'}")
            
            while True:
                choice = input("   是否刪除? (y/n/s=跳過): ").strip().lower()
                if choice in ['y', 'yes']:
                    files_to_remove.append(info['path'])
                    break
                elif choice in ['n', 'no', 's', 'skip']:
                    break
                else:
                    print("   請輸入 y (刪除) 或 n/s (跳過)")
        
        # 處理 log 檔案
        if analysis_result['log_files']:
            print(f"\n📝 發現 {len(analysis_result['log_files'])} 個 Log 檔案")
            while True:
                choice = input("是否清理所有 log 檔案? (y/n): ").strip().lower()
                if choice in ['y', 'yes']:
                    files_to_remove.extend([f['path'] for f in analysis_result['log_files']])
                    break
                elif choice in ['n', 'no']:
                    break
                else:
                    print("請輸入 y (清理) 或 n (跳過)")
        
        # 處理暫存檔案
        if analysis_result['temp_files']:
            print(f"\n🗑️ 發現 {len(analysis_result['temp_files'])} 個暫存檔案")
            while True:
                choice = input("是否清理所有暫存檔案? (y/n): ").strip().lower()
                if choice in ['y', 'yes']:
                    files_to_remove.extend([f['path'] for f in analysis_result['temp_files']])
                    break
                elif choice in ['n', 'no']:
                    break
                else:
                    print("請輸入 y (清理) 或 n (跳過)")
        
        return files_to_remove

    def remove_files(self, files_to_remove):
        """移除檔案（先備份）"""
        if not files_to_remove:
            print("\n✅ 沒有檔案需要清理")
            return
            
        print(f"\n🧹 開始清理 {len(files_to_remove)} 個檔案...")
        
        removal_report = {
            'backed_up': [],
            'removed': [],
            'failed': []
        }
        
        for file_path in files_to_remove:
            try:
                # 判斷檔案類型
                if file_path.endswith('.log'):
                    category = 'logs'
                elif any(file_path.endswith(ext) for ext in ['.tmp', '.temp', '.bak']):
                    category = 'temp'
                else:
                    category = 'suspicious'
                
                # 備份檔案
                backup_path = self.backup_file(file_path, category)
                removal_report['backed_up'].append({
                    'original': file_path,
                    'backup': backup_path
                })
                
                # 刪除原檔案
                os.remove(file_path)
                removal_report['removed'].append(file_path)
                print(f"✅ 已刪除: {os.path.relpath(file_path, self.backend_dir)}")
                
            except Exception as e:
                removal_report['failed'].append({
                    'path': file_path,
                    'error': str(e)
                })
                print(f"❌ 刪除失敗: {os.path.relpath(file_path, self.backend_dir)} - {e}")
        
        # 生成清理報告
        self.generate_cleanup_report(removal_report)
        
        print(f"\n🎉 清理完成!")
        print(f"✅ 成功刪除: {len(removal_report['removed'])} 個檔案")
        print(f"💾 備份位置: {self.backup_dir}")
        if removal_report['failed']:
            print(f"❌ 失敗: {len(removal_report['failed'])} 個檔案")

    def generate_cleanup_report(self, removal_report):
        """生成清理報告"""
        report_path = os.path.join(self.backup_dir, 'cleanup_report.json')
        
        report = {
            'cleanup_time': datetime.now().isoformat(),
            'backup_dir': self.backup_dir,
            'summary': {
                'backed_up': len(removal_report['backed_up']),
                'removed': len(removal_report['removed']),
                'failed': len(removal_report['failed'])
            },
            'details': removal_report
        }
        
        os.makedirs(os.path.dirname(report_path), exist_ok=True)
        with open(report_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        
        print(f"📄 清理報告已儲存: {report_path}")

def main():
    """主程式"""
    cleaner = UnusedFilesCleaner()
    
    print("🧹 社交媒體分析專案 - 未使用檔案清理工具")
    print("="*80)
    
    # 分析檔案
    analysis_result = cleaner.analyze_files()
    
    # 打印報告
    cleaner.print_analysis_report(analysis_result)
    
    # 互動式清理
    print(f"\n💡 備份目錄: {cleaner.backup_dir}")
    print("所有被刪除的檔案都會先備份到此目錄")
    
    while True:
        choice = input("\n是否開始互動式清理? (y/n): ").strip().lower()
        if choice in ['y', 'yes']:
            files_to_remove = cleaner.interactive_cleanup(analysis_result)
            cleaner.remove_files(files_to_remove)
            break
        elif choice in ['n', 'no']:
            print("清理已取消")
            break
        else:
            print("請輸入 y (開始清理) 或 n (取消)")

if __name__ == "__main__":
    main()
