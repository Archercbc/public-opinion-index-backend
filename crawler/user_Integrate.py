import json
import os
from collections import defaultdict

# --- 配置檔案路徑 ---
# 包含立委 JSON 檔案的資料夾
LEGISLATOR_DATA_FOLDER = os.path.join(os.path.dirname(__file__), 'cls_data')

# 輸出檔案的根目錄 (每個立委的檔案會放到這裡)
# 我們會創建一個新的子資料夾來存放這些輸出檔案，以保持整潔
OUTPUT_FOLDER = os.path.join(os.path.dirname(__file__), 'cls_data', 'individual_legislator_user_data_parsed')

# --- 核心邏輯函數 ---

def consolidate_comments_from_files_by_user_parsed():
    """
    從本地資料夾中讀取每個立委的 JSON 檔案，
    然後針對每個立委，將其所有用戶的留言標題、內容、情感標籤和情緒統整為
    一個包含多個留言字典的列表。
    """
    # 最終輸出數據結構：
    # { "立委姓名": { "用戶ID": [ { "標題": "...", "留言內容": "...", "情感標籤": "...", "情緒": "..." }, ... ] } }
    consolidated_output_for_all = {}

    if not os.path.exists(LEGISLATOR_DATA_FOLDER):
        print(f"錯誤：找不到資料夾 {LEGISLATOR_DATA_FOLDER}。請檢查路徑。")
        return {}

    # 遍歷資料夾中的所有 JSON 檔案
    for filename in os.listdir(LEGISLATOR_DATA_FOLDER):
        if filename.endswith('.json'):
            file_path = os.path.join(LEGISLATOR_DATA_FOLDER, filename)
            legislator_name = os.path.splitext(filename)[0]

            print(f"正在處理立委檔案：{filename} (立委: {legislator_name})...")

            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    comments_list = json.load(f)
            except json.JSONDecodeError:
                print(f"警告：檔案 {filename} 格式錯誤，跳過。")
                continue
            except Exception as e:
                print(f"讀取檔案 {filename} 時發生錯誤: {e}，跳過。")
                continue

            # 儲存當前立委下各用戶的留言列表
            # defaultdict 的預設值是 list
            user_comments_for_legislator = defaultdict(list)

            if not comments_list:
                print(f"  提示：檔案 {filename} 中沒有找到留言數據。")
                consolidated_output_for_all[legislator_name] = {}
                continue

            for record in comments_list:
                user = record.get('用戶')
                title = record.get('標題')
                comment_content = record.get('留言內容')
                sentiment_label = record.get('情感標籤')
                emotion_label = record.get('情緒')

                if not user:
                    continue

                # 建立單一留言的字典結構
                comment_data = {
                    "標題": str(title).strip() if title else "",
                    "留言內容": str(comment_content).strip() if comment_content else "",
                    "情感標籤": sentiment_label if sentiment_label else None,
                    "情緒": emotion_label if emotion_label else None
                }
                
                # 將這個留言字典添加到該用戶的留言列表中
                user_comments_for_legislator[user].append(comment_data) 

            # 將處理好的用戶留言列表添加到總輸出中
            consolidated_output_for_all[legislator_name] = dict(user_comments_for_legislator)

    print("\n所有立委的用戶留言統整完成。")
    return consolidated_output_for_all

def export_to_json(data, output_path):
    """
    將 Python 字典數據匯出為 JSON 檔案。
    """
    try:
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        print(f"數據已成功匯出到：{output_path}")
    except Exception as e:
        print(f"匯出 JSON 檔案時發生錯誤: {e}")

# --- 主執行區塊 ---
if __name__ == '__main__':
    print("--- 開始統整用戶留言並匯出為獨立 JSON 檔案 ---")
    
    # 執行統整操作，獲取所有立委的用戶留言數據
    all_consolidated_user_comments = consolidate_comments_from_files_by_user_parsed()

    # 確保輸出資料夾存在
    os.makedirs(OUTPUT_FOLDER, exist_ok=True)
    print(f"輸出資料夾已準備好: {OUTPUT_FOLDER}")

    # 針對每個立委，將其數據單獨匯出
    if all_consolidated_user_comments:
        for legislator_name, user_data in all_consolidated_user_comments.items():
            output_filename = f"{legislator_name}_user.json"
            individual_output_path = os.path.join(OUTPUT_FOLDER, output_filename)
            
            # 這裡直接匯出 user_data，它包含了該立委所有用戶的留言列表
            export_to_json(user_data, individual_output_path)
    else:
        print("沒有數據可以匯出。")

    print("--- 統整和匯出流程結束 ---")