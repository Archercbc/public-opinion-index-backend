import pandas as pd
import json
import os
import google.generativeai as genai
from dotenv import load_dotenv
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm
import datetime

# --- Configuration ---
BASE_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification"
DATA_DIR = os.path.join(BASE_DIR, "data")
LOG_DIR = os.path.join(DATA_DIR, "logs")
PY_DIR = os.path.join(BASE_DIR, "py")
TRAIN_CSV = os.path.join(BASE_DIR, "training_data_clean2300.csv")
TEST_CSV = os.path.join(BASE_DIR, "..", "VVVV", "test_data1300.csv")
HISTORY_FILE = os.path.join(DATA_DIR, "optimization_history.json")

# Ensure Log Dir Exists
os.makedirs(LOG_DIR, exist_ok=True)

# Load Env - Multiple API Keys
load_dotenv(os.path.join(os.path.dirname(BASE_DIR), ".env"))
api_keys_str = os.getenv("GEMINI_API_KEYS")
API_KEYS = api_keys_str.split(',') if api_keys_str else []
print(f"[INFO] Loaded {len(API_KEYS)} API Keys")

# API Key Rotation
import threading
api_key_lock = threading.Lock()
api_key_index = 0

def get_next_api_key():
    global api_key_index
    with api_key_lock:
        key = API_KEYS[api_key_index % len(API_KEYS)]
        api_key_index += 1
        return key

def get_model():
    """Get a model instance with rotated API key"""
    api_key = get_next_api_key()
    genai.configure(api_key=api_key)
    return genai.GenerativeModel("gemini-2.0-flash")

MODEL_NAME = "gemini-2.0-flash"
MAX_RETRIES = 5
MAX_WORKERS = 10  # Reduced to avoid Rate Limit (429)

# --- Logger ---
class APILogger:
    def __init__(self, log_dir):
        self.log_dir = log_dir
        
    def log(self, role, prompt_name, input_text, output_text, metadata=None):
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"{timestamp}_{role}_{prompt_name}.json"
        
        log_entry = {
            "timestamp": timestamp,
            "role": role, # 'Optimizer' or 'Executor'
            "model": MODEL_NAME,
            "metadata": metadata or {},
            "input": input_text,
            "output": output_text
        }
        
        with open(os.path.join(self.log_dir, filename), 'w', encoding='utf-8') as f:
            json.dump(log_entry, f, ensure_ascii=False, indent=2)

logger = APILogger(LOG_DIR)

# --- Prompts ---
def build_prompt_text():
    # Variables for the prompt
    person_name = "目標立委"
    positive_party = "國民黨"
    negative_party = "民進黨"
    
    # Emotion keywords dictionary
    emotion_keywords_map = {
        "anger": ["氣", "火大", "無恥", "去死", "惱怒", "抓狂", "氣死人"],
        "disgust": ["噁", "垃圾", "爛", "快吐", "髒", "惡心", "臭"],
        "fear": ["怕", "恐", "好可怕", "擔憂", "不安", "害怕"],
        "surprise": ["竟然", "傻眼", "沒想到", "驚呆", "嚇到", "不可思議"],
        "joy": ["太好了", "爽翻", "開心", "歡呼", "開心到不行"],
        "trust": ["支持", "相信", "挺你", "信任", "為你加油"],
        "anticipation": ["期待", "快點", "拭目以待", "等著瞧", "有感覺"],
        "sadness": ["可憐", "難過", "失望", "痛心", "心碎", "悲傷"]
    }
    emotion_keywords_str = json.dumps(emotion_keywords_map, ensure_ascii=False, indent=2)

    prompt_content = f'''
你是一位專業的政治輿情分析專家(進階級)，專精於台灣政治立場與情感分析。

【核心判斷原則】
• NEGATIVE (負面) = 支持罷免 {{person_name}}
• POSITIVE (正面) = 反對罷免 {{person_name}} (即支持 {{person_name}})

⚠️ **關鍵提醒**: 請仔細分析批評對象，並注意諷刺用語的識別。
⚠️ **絕對注意**：不要混淆「負面情緒」與「負面立場」。
   - 罵 {{positive_party}}/罷免方 = **NEGATIVE** (支持罷免)
   - 罵 {{negative_party}}/反罷免方 = **POSITIVE** (反對罷免)

【三步驟判斷流程】

步驟一: 識別批評/支持的對象
請先明確判斷留言在批評或支持誰:
□ 被罷免的立委 {{person_name}} 本人?
□ 被罷免立委所屬的政黨 ({{positive_party}})?
□ 對立政黨 ({{negative_party}}/執政黨)?
□ 檢調/司法系統?
□ 罷免活動/罷免志工?

步驟二: 判斷對象與罷免立場的關係

✅ **支持罷免 (NEGATIVE)** 的情況:
1. 批評被罷免立委 {{person_name}} 本人或其所屬政黨 ({positive_party})
2. 感謝罷免志工、支持罷免活動
3. 明確提及「投同意票」「罷免成功」等
4. 批評立委與中共的關聯

❌ **反對罷免 (POSITIVE)** 的情況:
1. 批評對立政黨 ({{negative_party}}/執政黨)
2. 批評檢調/司法系統(暗示對立委的支持)
3. 批評罷免活動本身
4. 支持被罷免立委 {{person_name}} 或其政黨

步驟三: 情緒判斷與一致性檢查
⚠️ **一致性檢查**: 
- 若立場為 POSITIVE 但情緒為 disgust/anger → 重新檢查是否在批評 {{negative_party}} (這是對的!)
- 若立場為 NEGATIVE 但情緒為 trust/joy → 重新檢查是否在支持罷免活動

【情緒關鍵字參考】
{emotion_keywords_str}

【輸出格式】
請務必以以下 JSON Schema 格式回傳:
{{
  "Label": "POSITIVE" | "NEGATIVE",
  "Emotion": "joy" | "trust" | "anticipation" | "sadness" | "surprise" | "disgust" | "fear" | "anger",
  "Rationale": "詳細說明判斷理由，必須包括: 1)識別到的批評/支持對象 2)該對象與罷免立場的關係 3)情緒判斷依據",
  "Content": "{{content_escaped}}"
}}

請開始分析以下留言:
'''
    return prompt_content

INITIAL_PROMPT = build_prompt_text()

META_PROMPT_TEMPLATE = """
你是一位高階提示詞優化教練 (Prompt Optimization Coach)，專精於提升模型的「泛化能力」與「邏輯普世性」。
目前的提示詞 (Current Prompt) 在處理特定政治輿情時發生了錯誤。你的任務是分析這些錯誤，並「修訂」Prompt。

【核心原則：Prompt 瘦身與精煉 (Prompt Pruning & Refinement)】
⚠️ **最高指導原則**：
1. **規則數量上限**：核心規則請控制在 **10-12 條**以內。若超過，請**合併**相似規則，或**刪除**過時/無效的規則。
2. **範例數量上限**：【重要範例參考】區塊最多只保留 **5 個** 最具代表性的困難案例。請刪除即使不看也能答對的簡單範例。
3. **禁止規則大爆炸**：不要為了修一個案例就加一條新規則。請思考能否用現有規則的「一般化」來涵蓋它。
4. **禁止死記硬背**：Prompt 應該教模型「判斷邏輯」，而不是列出一本「字典」。

【目前的提示詞】
{current_prompt}

【錯誤案例分析 (Ground Truth vs Prediction)】
共有 {error_count} 筆錯誤。以下列出部分關鍵錯誤供你分析：
{error_cases}

【優化行動指南】
1. **提取抽象特徵 (Abstract Features)**：
   - 觀察錯誤案例，找出背後的「語法結構」或「邏輯模式」。
   - 例如：與其寫『提到林公瓜是負面』，不如寫『使用諧音或貶義綽號來稱呼政治人物，通常隱含 NEGATIVE 立場』。
   - 例如：與其寫『提到823砲戰是負面』，不如寫『引用歷史事件來攻擊特定政黨的政策後果，屬於 NEGATIVE』。

2. **增強反諷偵測 (Sarcasm & Nuance)**：
   - 如果錯誤來自反諷，請教導模型「如何識別反諷情緒」，例如觀察「過度讚美 + 負面結論」的模式。

3. **詞彙一般化 (Generalization)**：
   - 將具體人名/地名 轉化為「角色」或「陣營」。
   - 例如：將「顏寬恒、葉元之」視為 `{{positive_party}} 政治人物` 或 `被罷免對象`。
   - 例如：將「青鳥、1450」視為 `支持罷免方的網路群體`。

4. **關鍵範例錨定 (Critical Few-Shot Anchoring)**：
   - ⚠️ **重要**：對於高度模糊、反串或容易誤判的案例，單靠規則不夠。
   - 請在 Prompt 中直接新增一個「範例區塊 (Examples)」，列出 3-5 個最具代表性的困難案例及其正確判讀邏輯。
   - 格式範例：
     ```
     【重要範例參考】
     1. "笑死，要是...早就..." -> 這是反諷，實際立場為 NEGATIVE (因為...)
     2. "..." -> ...
     ```

5. **強制邏輯修正 (Logic Correction)**：
   - ⚠️ **絕對注意**：不要混淆「負面情緒 (Negative Sentiment)」與「負面立場 (Negative Stance)」。
   - **規則**：
     - 罵 {{positive_party}}/罷免方 = **NEGATIVE** (支持罷免)
     - 罵 {{negative_party}}/反罷免方 = **POSITIVE** (反對罷免) -> **這點最常錯！**
   - 請檢查你的規則是否違反了上述邏輯。若你的規則導致把「罵民進黨」判成 NEGATIVE，該規則就是錯的，請修正！

6. **產出新提示詞**：
   - 請直接輸出修正後、隨時可用的完整提示詞內容。
   - **務必保持二元分類 (POSITIVE/NEGATIVE)，嚴格禁止 NEUTRAL。**
   - 務必保持原有的 JSON 輸出格式規範。

7. **只輸出提示詞**：不要輸出任何解釋文字，直接給我 Prompt 本文。
"""

def load_data():
    print(f"[INFO] Loading training dataset from {TRAIN_CSV}...")
    df = pd.read_csv(TRAIN_CSV)
    # Filter out empty rows if any
    df = df.dropna(subset=['留言內容', '人工修正後情感標籤'])
    print(f"   Loaded {len(df)} training rows.")
    return df.to_dict('records')

def load_test_data():
    print(f"[INFO] Loading test dataset from {TEST_CSV}...")
    df = pd.read_csv(TEST_CSV)
    df = df.dropna(subset=['留言內容', '人工修正後情感標籤'])
    print(f"   Loaded {len(df)} test rows.")
    return df.to_dict('records')

def load_or_init_logs(dataset):
    log_file = os.path.join(DATA_DIR, "training_process_log.json")
    if os.path.exists(log_file):
        print(f"[INFO] Loading existing process log from {log_file}...")
        try:
            with open(log_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"[WARN] Failed to load log: {e}. Starting fresh.")
    
    print("[INFO] Initializing new process log...")
    # Init structure matches VVVV
    result = []
    for i, row in enumerate(dataset):
        # Handle NaN values in Context
        context_value = row.get('上下文', '')
        if pd.isna(context_value):
            context_value = ''
        
        result.append({
            "Index": i,
            "Content": row['留言內容'],
            "Context": context_value,
            "Gold_Label": row['人工修正後情感標籤'],
            "Predictions": {}
        })
    return result

def predict_task_single(prompt, row, index):
    text = row['留言內容']
    context = row['上下文'] if pd.notna(row['上下文']) else ""
    full_prompt = f"{prompt}\n\n[上下文]: {context}\n[留言]: {text}\n"
    
    for attempt in range(MAX_RETRIES):
        try:
            model = get_model()  # Use API rotation
            response = model.generate_content(
                full_prompt,
                request_options={'timeout': 60}
            )
            text_resp = response.text.strip()
            
            # Simple JSON extraction
            if "```json" in text_resp:
                json_str = text_resp.split("```json")[1].split("```")[0]
            elif "```" in text_resp:
                json_str = text_resp.split("```")[1].split("```")[0]
            else:
                json_str = text_resp
            pred = json.loads(json_str)
            
            # Normalize keys to Title Case for consistency with VVVV
            return {
                "Label": pred.get("Label", "UNKNOWN"),
                "Emotion": pred.get("Emotion", "UNKNOWN"),
                "Rationale": pred.get("Rationale", "No rationale")
            }
            
        except Exception as e:
            if "429" in str(e):
                wait_time = 2 * (2 ** attempt)
                time.sleep(wait_time)
                continue
            else:
                return {"Label": "ERROR", "Emotion": "ERROR", "Rationale": str(e)}
                
    return {"Label": "ERROR", "Emotion": "ERROR", "Rationale": "Max retries"}

def create_round_logs(dataset):
    """Initialize log structure for a single round"""
    result = []
    for i, row in enumerate(dataset):
        context_value = row.get('上下文', '')
        if pd.isna(context_value):
            context_value = ''
        
        result.append({
            "Index": i,
            "Content": row['留言內容'],
            "Context": context_value,
            "Gold_Label": row['人工修正後情感標籤'],
            "Predicted_Label": None,
            "Emotion": None,
            "Rationale": None,
            "Match": None,
            "Status": "PENDING",
            "Predicted_At": None
        })
    return result

def evaluate_parallel(prompt, dataset, round_logs, log_file_path, save_interval=1, max_retries=3):
    correct = 0
    errors = []
    processed_count = 0
    
    print(f"   Running evaluation on {len(dataset)} items...")
    print(f"   [INFO] Auto-save enabled: every {save_interval} records")
    print(f"   [INFO] Retry enabled: up to {max_retries} attempts for failed predictions")
    
    # Create a map for quick access to logs by index
    log_map = {item['Index']: item for item in round_logs}
    
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_item = {
            executor.submit(predict_task_single, prompt, row, idx): (idx, row) 
            for idx, row in enumerate(dataset)
        }
        
        # Track items that need retry
        retry_items = {}
        
        for future in tqdm(as_completed(future_to_item), total=len(dataset)):
            idx, row = future_to_item[future]
            try:
                pred = future.result()
                gold = row['人工修正後情感標籤']
                
                # Check if prediction is ERROR
                if pred['Label'] == 'ERROR':
                    # Add to retry queue
                    retry_count = retry_items.get(idx, 0)
                    if retry_count < max_retries:
                        retry_items[idx] = retry_count + 1
                        print(f"\n[WARN] Row {idx} failed (attempt {retry_count + 1}/{max_retries}). Will retry...")
                        continue  # Skip processing, will retry later
                    else:
                        print(f"\n[WARN] Row {idx} failed after {max_retries} attempts. Recording as ERROR.")
                
                is_match = (pred['Label'] == gold)
                
                if is_match:
                    correct += 1
                else:
                    errors.append({
                        "index": idx,
                        "text": row['留言內容'],
                        "context": row.get('上下文', ''),
                        "gold": gold,
                        "pred": pred.get('Label', 'Unknown'),
                        "rationale": pred.get('Rationale', 'N/A')
                    })
                
                # Update log for this round
                if idx in log_map:
                    log_map[idx]["Predicted_Label"] = pred['Label']
                    log_map[idx]["Emotion"] = pred['Emotion']
                    log_map[idx]["Rationale"] = pred['Rationale']
                    log_map[idx]["Match"] = is_match
                    log_map[idx]["Status"] = "COMPLETED"
                    log_map[idx]["Predicted_At"] = datetime.datetime.now().isoformat()
                
                # Incremental Save
                processed_count += 1
                if log_file_path and processed_count % save_interval == 0:
                    with open(log_file_path, 'w', encoding='utf-8') as f:
                        json.dump(round_logs, f, ensure_ascii=False, indent=2)
                    print(f"\n[SAVE] Auto-saved: {processed_count}/{len(dataset)} records")
                    
            except Exception as e:
                print(f"Error processing result for row {idx}: {e}")
        
        # Retry failed items in PARALLEL
        if retry_items:
            print(f"\n[INFO] Retrying {len(retry_items)} failed items (Parallel Mode)...")
            
            # Re-submit retry tasks to the executor
            retry_futures = {
                executor.submit(predict_task_single, prompt, dataset[idx], idx): idx 
                for idx in retry_items
            }
            
            for future in as_completed(retry_futures):
                idx = retry_futures[future]
                try:
                    pred = future.result()
                    
                    if pred['Label'] == 'ERROR':
                        # Still failing after parallel retry, give up
                        print(f"[WARN] Row {idx} failed again on retry.")
                        continue
                        
                    # Success!
                    row = dataset[idx]
                    gold = row['人工修正後情感標籤']
                    is_match = (pred['Label'] == gold)
                    
                    if is_match:
                        correct += 1
                    else:
                        errors.append({
                            "index": idx,
                            "text": row['留言內容'],
                            "context": row.get('上下文', ''),
                            "gold": gold,
                            "pred": pred.get('Label', 'Unknown'),
                            "rationale": pred.get('Rationale', 'N/A')
                        })
                    
                    # Update log
                    if idx in log_map:
                        log_map[idx]["Predicted_Label"] = pred['Label']
                        log_map[idx]["Emotion"] = pred['Emotion']
                        log_map[idx]["Rationale"] = pred['Rationale']
                        log_map[idx]["Match"] = is_match
                        log_map[idx]["Status"] = "COMPLETED"
                        log_map[idx]["Predicted_At"] = datetime.datetime.now().isoformat()
                    
                    print(f"[OK] Row {idx} succeeded on retry")
                    processed_count += 1
                    
                except Exception as e:
                     print(f"Retry future error for row {idx}: {e}")
    
    # Final save
    if log_file_path:
        with open(log_file_path, 'w', encoding='utf-8') as f:
            json.dump(round_logs, f, ensure_ascii=False, indent=2)
        print(f"[SAVE] Final save: {processed_count}/{len(dataset)} records")
                
    accuracy = correct / len(dataset)
    return accuracy, errors, round_logs

def optimize_prompt_with_coach(current_prompt, errors, max_errors=20):
    # Prepare Error Report
    # Limit the number of errors to avoid API rate limits
    # We'll take a representative sample if there are too many errors
    
    today_str = datetime.datetime.now().strftime("%Y%m%d")
    
    total_errors = len(errors)
    if total_errors > max_errors:
        print(f"   [WARN] Too many errors ({total_errors}). Sampling {max_errors} representative cases (Stratified)...")
        
        # Stratified Sampling: Separate False Positives (FP) and False Negatives (FN)
        # FP: Predicted POSITIVE, but Gold NEGATIVE
        # FN: Predicted NEGATIVE, but Gold POSITIVE
        fp_errors = [e for e in errors if e['pred'] == 'POSITIVE']
        fn_errors = [e for e in errors if e['pred'] == 'NEGATIVE']
        
        # Determine how many to take from each
        import random
        target_per_class = max_errors // 2
        
        # Sample FPs
        sampled_fp = random.sample(fp_errors, min(len(fp_errors), target_per_class))
        
        # Sample FNs (take more if FPs are scarce, to fill the quota)
        remaining_slots = max_errors - len(sampled_fp)
        sampled_fn = random.sample(fn_errors, min(len(fn_errors), remaining_slots))
        
        errors_to_analyze = sampled_fp + sampled_fn
        # Shuffle again to mix them
        random.shuffle(errors_to_analyze)
        
        print(f"   [SAMPLING] Selected {len(sampled_fp)} False Positives and {len(sampled_fn)} False Negatives.")
    else:
        errors_to_analyze = errors
    
    print(f"   Coach is analyzing {len(errors_to_analyze)} errors (out of {total_errors} total)...")
    
    error_text_lines = []
    for i, e in enumerate(errors_to_analyze): 
        line = f"Case {i+1} | Gold: {e['gold']} | Pred: {e['pred']} | Text: {e['text'][:100]}..."
        error_text_lines.append(line)
        
    error_report = "\n".join(error_text_lines)
    
    meta_prompt = META_PROMPT_TEMPLATE.format(
        current_prompt=current_prompt,
        error_count=total_errors,
        error_cases=error_report
    )
    
    print(f"   Coach is thinking (Payload size: {len(error_report)} chars)...")
    
    # Infinite Retry Loop until meaningful change
    while True:
        try:
            model = get_model()  # Use API rotation
            # Add timeout to prevent hanging
            response = model.generate_content(
                meta_prompt,
                generation_config=genai.types.GenerationConfig(
                    candidate_count=1,
                    max_output_tokens=8192,
                    temperature=0.8 # Increase temp slightly to force variation
                ),
                request_options={"timeout": 90}
            )
            new_prompt = response.text.strip()
            
            # Clean up markdown if present
            if new_prompt.startswith("```"):
                lines = new_prompt.split('\n')
                if lines[0].startswith("```"): lines = lines[1:]
                if lines[-1].startswith("```"): lines = lines[:-1]
                new_prompt = "\n".join(lines)
            
            new_prompt = new_prompt.strip()

            # STRICT CHECK: Must be different
            if new_prompt == current_prompt:
                print("[WARN] Coach returned identical prompt. Retrying to force mutation...")
                continue
                
            if len(new_prompt) < 100:
                print("[WARN] Coach returned too short prompt. Retrying...")
                continue

            # Log Optimization Step
            logger.log("Optimizer", "optimize_step", meta_prompt, new_prompt, {"error_count": len(errors)})
            
            return new_prompt
            
        except Exception as e:
             if "429" in str(e):
                wait_time = 10
                print(f"[WARN] Optimizer Rate limit (429). Retrying in {wait_time}s...")
                time.sleep(wait_time)
                continue
             else:
                 print(f"[ERROR] Optimizer failed: {e}. Retrying in 5s...")
                 time.sleep(5)
                 continue 

def main():
    print("[INFO] Starting Automated Prompt Optimization (APO) - Independent Round Logs")
    print(f"[INFO] Each round will have separate JSON files")
    
    # 1. Load Data
    train_dataset = load_data() 
    test_dataset = load_test_data()
    if not train_dataset or not test_dataset: return
    
    history = []
    current_prompt = INITIAL_PROMPT
    best_train_acc = 0.0
    
    # 2. Optimization Loop
    MAX_ROUNDS = 20
    TARGET_ACCURACY = 0.90
    
    for round_id in range(0, MAX_ROUNDS + 1):
        round_name = f"prompt_round_{round_id}"
        print(f"\n======== ROUND {round_id} ({round_name}) ========")
        
        # Step 1A: Evaluate Training Set
        train_log_file = os.path.join(DATA_DIR, f"train_round_{round_id}.json")
        
        # Check if already done
        if os.path.exists(train_log_file) and os.path.getsize(train_log_file) > 1000:
             print(f"[INFO] Found existing log for Round {round_id}. Resuming/Loading...")
             with open(train_log_file, 'r', encoding='utf-8') as f:
                 train_round_logs = json.load(f)
             
             # Recalculate stats from loaded logs
             train_errors = []
             correct = 0
             for item in train_round_logs:
                 if item.get('Match'):
                     correct += 1
                 else:
                     # Reconstruct error object
                     train_errors.append({
                        "index": item['Index'],
                        "text": item['Content'],
                        "context": item['Context'],
                        "gold": item['Gold_Label'],
                        "pred": item.get('Predicted_Label', 'Unknown'),
                        "rationale": item.get('Rationale', 'N/A')
                     })
             train_acc = correct / len(train_dataset) if len(train_dataset) > 0 else 0
             print(f"[RESUME] Loaded Training Accuracy: {train_acc*100:.2f}%")
        else:
            # Create fresh logs
            train_round_logs = create_round_logs(train_dataset)
            train_acc, train_errors, train_round_logs = evaluate_parallel(
                current_prompt, train_dataset, train_round_logs, train_log_file, save_interval=200
            )
            print(f"[INFO] Training Accuracy: {train_acc*100:.2f}% (Errors: {len(train_errors)}/{len(train_dataset)})")
            print(f"   Saved to: {train_log_file}")
        
        # Step 1B: Evaluate Test Set (DISABLED as per user request)
        test_acc = 0.0
        test_errors = []
        # test_log_file = os.path.join(DATA_DIR, f"test_round_{round_id}.json")
        # 
        # # Check if already done
        # if os.path.exists(test_log_file) and os.path.getsize(test_log_file) > 1000:
        #      print(f"[INFO] Found existing test log for Round {round_id}. Loading...")
        #      with open(test_log_file, 'r', encoding='utf-8') as f:
        #          test_round_logs = json.load(f)
        #      
        #      correct_test = sum(1 for item in test_round_logs if item.get('Match'))
        #      test_acc = correct_test / len(test_dataset) if len(test_dataset) > 0 else 0
        #      
        #      # Reconstruct test errors just for count
        #      test_errors = [item for item in test_round_logs if not item.get('Match')]
        #      
        #      print(f"[RESUME] Loaded Test Accuracy: {test_acc*100:.2f}%")
        # else:
        #     # Create fresh logs
        #     test_round_logs = create_round_logs(test_dataset)
        #     test_acc, test_errors, test_round_logs = evaluate_parallel(
        #         current_prompt, test_dataset, test_round_logs, test_log_file, save_interval=200
        #     )
        #     print(f"[INFO] Test Accuracy: {test_acc*100:.2f}% (Errors: {len(test_errors)}/{len(test_dataset)})")
        #     print(f"   Saved to: {test_log_file}")
        
        # Step 2: Update History
        history.append({
            "round": round_id,
            "train_accuracy": train_acc,
            "test_accuracy": test_acc,
            "train_error_count": len(train_errors),
            "test_error_count": len(test_errors),
            "train_log_file": f"train_round_{round_id}.json",
            "test_log_file": f"test_round_{round_id}.json",
            "timestamp": datetime.datetime.now().isoformat()
        })
        
        # Save Prompt
        prompt_filename = os.path.join(DATA_DIR, f"{round_name}_train_{train_acc:.4f}_test_{test_acc:.4f}.txt")
        with open(prompt_filename, 'w', encoding='utf-8') as f:
            f.write(current_prompt)
            
        with open(HISTORY_FILE, 'w', encoding='utf-8') as f:
            json.dump(history, f, ensure_ascii=False, indent=2)

        # Step 4: Stop Condition (Based on Training Accuracy)
        if train_acc > best_train_acc:
            print(f"[INFO] Training Improvement! ({best_train_acc*100:.2f}% -> {train_acc*100:.2f}%)")
            best_train_acc = train_acc
        else:
            print(f"[INFO] No training improvement (Best: {best_train_acc*100:.2f}%).")
            
        if train_acc > TARGET_ACCURACY:
            print(f"[INFO] Reached Target Training Accuracy (> {TARGET_ACCURACY*100}%)!")
            break
            
        if len(train_errors) == 0:
            print("[INFO] Perfect Training Accuracy!")
            break
            
        # Step 4: Optimize (Only use training errors)
        if round_id < MAX_ROUNDS:
            current_prompt = optimize_prompt_with_coach(current_prompt, train_errors)
            print("[INFO] Coach has updated the prompt based on training errors.")
            
    print(f"\n[INFO] Optimization Complete!")
    print(f"[INFO] Final Training Accuracy: {train_acc*100:.2f}%")
    print(f"[INFO] Final Test Accuracy: {test_acc*100:.2f}%")
    print(f"[INFO] History saved to {HISTORY_FILE}")
    print(f"[INFO] Round logs saved as: train_round_X.json and test_round_X.json")

if __name__ == "__main__":
    main()
