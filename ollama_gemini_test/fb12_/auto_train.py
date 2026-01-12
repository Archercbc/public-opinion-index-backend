import csv
import json
import requests
import os
import time
import sys
import traceback
from datetime import datetime

# Force UTF-8 encoding for Windows console
sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

# --- Configuration ---
DATA_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb10_fresh\training_data2000.csv"
TEST_DATA_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb10_fresh\test_data300.csv"
OUTPUT_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb10_fresh\prompt"
HIS_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb10_fresh\his"
VAL_HIS_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb10_fresh\val_his" # New Validation History Dir
LOG_FILE = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb10_fresh\training_log.json"
VAL_LOG_FILE = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb10_fresh\validation_log.json"
OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "qwen2.5"
BATCH_SIZE = 200        # Training batch size

# Ensure output directories exist
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(HIS_DIR, exist_ok=True)
os.makedirs(VAL_HIS_DIR, exist_ok=True)

# --- Base Knowledge ---
BASE_POLITICAL_KNOWLEDGE = """
=== 🏛️ 台灣政治基礎知識 (Base Context) ===
1. **執政黨**：民進黨 (DPP, 綠營)。代表人物：賴清德 (總統)、蘇貞昌、柯建銘。
   - 關聯詞：塔綠班、綠共、1450、青鳥、党、EE、Lie神。
2. **在野黨**：
   - **國民黨 (KMT, 藍營)**：韓國瑜 (立法院長)、徐巧芯、王鴻薇、朱立倫、侯友宜。
     - 關聯詞：藍白拖、9.2、輸不起、韓導。
3. **重要關鍵字與隱喻 (Critical Metaphors)**：
   - **青鳥 (Blue Bird)**：指民進黨 (DPP) 支持者 (正面稱呼)。
   - **傻鳥/青鳥公/青鳥公公**：指民進黨支持者 (反對營使用的貶義稱呼)。
   - **小草 (Little Grass)**：指民眾黨 (TPP) 支持者 (正面稱呼)。
   - **雜草/蔥粉**：指民眾黨支持者 (貶義)。
   - **蔥哥/國昌老師**：黃國昌 (民眾黨)。
   - **塔綠班/綠共**：嘲諷民進黨霸道如共產黨/塔利班。
   - **哥布林**：形容民進黨支持者 (貶義)。

4. **重要判斷原則**：
   - **敵人的敵人是朋友**：若留言攻擊「A陣營」，而貼文主角是「B陣營 (A的對手)」，則對B陣營為 **POSITIVE**。
   - **無上下文時的主體推斷**：若 `context` 為空，請由留言內容「攻擊的對象」反推「隱含的主角」。
     - 例：「塔綠班去死」 -> 攻擊 DPP -> 若預設主角為 DPP，則為 NEGATIVE。
   - **罷免案特殊邏輯 (Recall Logic)**：
     - 若貼文主題為「罷免謝國樑/國民黨」，此時：
       - **攻擊民進黨/罷鳥/青鳥** = **反對罷免** = **支持謝國樑 (POSITIVE)**。
       - **支持罷免/拆樑** = **攻擊謝國樑 (NEGATIVE)**。
     - 務必區分「支持罷免行動」與「支持被罷免人」是相反的。
"""

# --- The Base Prompt Logic ---
def get_system_prompt(learned_rules):
    rules_text = ""
    if learned_rules:
        rules_text = "\n\n=== 🧠 累積政治領域知識與判斷邏輯 (Learned Domain Knowledge) ===\n" + "\n".join([f"- {rule}" for rule in learned_rules]) + "\n請在判斷時優先依據上述知識與邏輯進行推論。"

    base = f"""
你是一位專精於「台灣政治社群」的輿情分析專家。你的核心任務是：根據「貼文上下文」與「留言內容」，判斷該留言對於「貼文相關的政治人物/陣營」是屬於 **正面支持 (POSITIVE)** 還是 **負面批評 (NEGATIVE)**。

{BASE_POLITICAL_KNOWLEDGE}

⚠️ **關鍵原則：政治立場優先於字面情緒**
1. **敵人的敵人是朋友**：若留言在攻擊「貼文主角的政治對手」，這對貼文主角是 **POSITIVE**。
2. **反串與諷刺**：政治留言常包含大量反串（例如：假裝支持但實則嘲諷）。必須根據上下文（如：提及特定爭議事件、候選人外號）來識破。
3. **特定詞彙知識**：
   - 負面詞彙可能代表正面立場（例如：痛罵「塔綠班」可能代表支持藍/白陣營）。
   - 正面詞彙可能代表負面立場（例如：「恭喜大罷免成功」對被罷免者是 **NEGATIVE**）。

1) 期待輸入（Input）格式
- context: 貼文或話題的文字（此為判斷基準。**若此欄位為空，請從留言內容推斷討論的主角**）
- comments: 陣列，每項包含 id, text 等
- config: 設定參數

2) 處理步驟（Think step by step）
a. **識別主體與立場**：
   - 上下文的主角是誰？（若 context 空白，請偵測留言提到的名字，如：徐巧芯、柯文哲、高虹安...）
   - 留言者是屬於哪個陣營？（藍、綠、白、中間選民？）
   - 留言者的意圖是「支持主角」還是「反對主角」？

b. **應用領域知識**：
   - 識別政治黑話（如：1450、青鳥、柯糞、綠共...）。
   - 識別具體事件（如：違建、罷免、弊案）。
   {rules_text}

c. **綜合判斷**：
   - 僅依據「對主角的利害關係」輸出 positive 或 negative。
   - 若為純粹無意義謾罵或無關留言，視為 negative (或依 context 判斷偏向)。

d. **自我診斷**：
   - 如果判斷錯誤，請提供「缺乏的背景知識」或「沒看懂的邏輯」，而不僅僅是「忽略了負面詞」。

3) 嚴格 JSON 輸出架構
Top-level: batch_id, results, diagnostics (包含 suggested_prompt_improvements)

{{
  "batch_id": "請回填",
  "results": [
    {{
      "id": 0,
      "sentiment": "POSITIVE 或 NEGATIVE",
      "rationale": "請用繁體中文詳細解釋判斷理由，包含識別到的實體、陣營與邏輯。",
      "highlights": ["關鍵字1", "關鍵字2"],
      "confidence": 0.0到1.0
    }}
  ],
  "diagnostics": {{
    "suggested_prompt_improvements": [
      "若本案例判錯或不確定，請根據【應用領域知識】步驟，生成一條具體的政治邏輯規則 (String)。",
      "例如：『詞彙XX通常用於諷刺YY陣營』"
    ]
  }}
}}

6) 輸出限制
- sentiment 僅能為 "POSITIVE" 或 "NEGATIVE"。
"""
    return base

# --- Helper Functions ---

def call_ollama(prompt, model=MODEL_NAME):
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1}
    }
    try:
        response = requests.post(OLLAMA_URL, json=payload, timeout=120)
        response.raise_for_status()
        return response.json().get("response", "")
    except Exception as e:
        print(f"Error calling Ollama: {e}")
        return ""

def consolidate_rules(existing_rules, new_suggestions):
    if not new_suggestions:
        return existing_rules

    print("  [AI] PE2 Consolidating Knowledge (Filtering Shortcut Learning)...")
    prompt = f"""
你是一位執行 PE2 (Prompt Engineering 2.0) 的知識庫管理員。
我們有一個「台灣政治社群」的知識庫，目標是收集「穩健的邏輯 (Robust Logic)」。

現有規則：
{json.dumps(existing_rules, ensure_ascii=False, indent=2)}

新建議規則：
{json.dumps(new_suggestions, ensure_ascii=False, indent=2)}

【任務】
將新建議整合進現有規則庫。

⚠️ **關鍵過濾機制 (Anti-Shortcut Learning)**：
1. **拒絕膚淺特徵**：刪除「看到單字XX就判斷YY」的簡單規則，除非它包含具體的政治術語（如：塔綠班、藍白拖）。
2. **優先邏輯推理**：保留解釋「為什麼」的規則（例如：「因為XX是對手的口號，所以...」）。
3. **合併重複**：若新規則與舊規則概念重複，請保留描述更精確的那一條。
4. **策略**：Accumulate & Refine。

請輸出一個純 JSON 字串陣列 (List of strings) 包含整合後的最終知識庫。
"""
    response = call_ollama(prompt)
    try:
        start = response.find('[')
        end = response.rfind(']') + 1
        if start != -1 and end != -1:
            parsed = json.loads(response[start:end])
            
            # Normalize to list of strings
            final_rules = []
            if isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, str):
                        final_rules.append(item)
                    elif isinstance(item, dict):
                        # Try to find the rule text in values
                        vals = list(item.values())
                        if vals: final_rules.append(str(vals[0]))
            
            if final_rules:
                return final_rules

    except:
        print("  [Error] Failed to parse consolidated rules. Keeping old rules + raw new ones.")
    return list(set(existing_rules + new_suggestions))

def analyze_error(item, prediction, ground_truth):
    """
    [PE2 Concept] Proposal Model (Mproposal):
    Detailed Step-by-Step Analysis to avoid 'Shortcut Learning' and produce 'Robust Rules'.
    """
    print("    [AI] PE2 Analyzing error (Deep Reasoning)...")
    prompt = f"""
你是一位專精於「自動化提示工程 (PE2)」的專家。你的目標是優化一個 AI 模型的 System Prompt。
該模型在以下案例中發生錯誤：

【錯誤案例】
- 留言內容："{item['text']}"
- 貼文上下文："{item.get('context', '')}"
- AI 預測：{prediction} (錯誤)
- 真實標籤：{ground_truth} (正確)

{BASE_POLITICAL_KNOWLEDGE}

【PE2 分析步驟】
請一步步思考 (Chain of Thought)：

1. **情境重建 (Context Reconstruction)**：
   - 若上下文 (context) 為空，留言是在罵誰？挺誰？
   - 隱含的主角是誰？(例如：罵「傻鳥」= 攻擊民進黨支持者)。

2. **錯誤歸因 (Error Attribution)**：
   - 是關鍵字解讀錯誤 (例如：不懂「傻鳥」是貶義)？
   - 是邏輯推論錯誤 (例如：懂貶義，但搞錯了與主角的關係)？
   - 是反串/諷刺沒看出來？

3. **規則構建 (Rule Formulation)**：
   - 請提出一條**具體、高信賴度**的判斷邏輯。
   - 格式建議：『當留言提及 [關鍵字] 時，通常指 [特定陣營/人物]；若此時上下文主角為 [某陣營]，則判定為 [POS/NEG]。』

【輸出任務】
請輸出一條精煉的**「政治判斷規則 (Rule String)」**。
只輸出規則本身，不需要其他解釋。
"""
    rule = call_ollama(prompt)
    return rule.strip().strip('"').strip("'")

def normalize_label(label_text):
    label_text = label_text.strip().upper()
    if "正面" in label_text or "POSITIVE" in label_text: return "POSITIVE"
    if "負面" in label_text or "NEGATIVE" in label_text: return "NEGATIVE"
    return "UNKNOWN"


def run_validation(sys_prompt, test_data):
    """
    Run validation on test set using the current system prompt.
    Returns: accuracy (0.0-1.0)
    """
    print(f"\\n--- 🧪 Running Validation (Items: {len(test_data)}) ---")
    correct_count = 0
    total_count = 0
    detailed_results = []
    
    for idx, item in enumerate(test_data):
        # Progress every 50 items
        if (idx + 1) % 50 == 0:
            print(f"  Validating {idx + 1}/{len(test_data)}...")

        comments_payload = [{"id": 0, "text": item["text"]}]
        input_payload = {
            "context": item["context"], 
            "comments": comments_payload,
            "config": {"confidence_threshold": 0.7}
        }
        
        full_prompt = f"{sys_prompt}\\n\\nInput:\\n{json.dumps(input_payload, ensure_ascii=False)}"
        
        try:
            resp_str = call_ollama(full_prompt)
            resp_json = json.loads(resp_str)
            results = resp_json.get("results", [])
            
            if results:
                res = results[0]
                prediction = normalize_label(res.get("sentiment", ""))
                actual = normalize_label(item["label"])
                
                is_correct = (prediction == actual)
                if is_correct: correct_count += 1
                
                # Record Detail
                detailed_results.append({
                    "text": item["text"],
                    "context": item["context"],
                    "expected": actual,
                    "prediction": prediction,
                    "is_correct": is_correct,
                    "rationale": res.get("rationale", ""),
                    "highlights": res.get("highlights", [])
                })
            else:
                 detailed_results.append({
                    "text": item["text"],
                    "error": "No results returned"
                })

            total_count += 1
        except Exception as e:
            detailed_results.append({
                "text": item["text"],
                "error": f"Exception: {e}"
            })
            continue
            
    accuracy = correct_count / total_count if total_count > 0 else 0
    print(f"  ✅ Validation Accuracy: {accuracy:.2%} ({correct_count}/{total_count})")
    return accuracy, detailed_results

def run_training():
    print(f"Starting Training Process...")
    print(f"Input Data: {DATA_PATH}")
    print(f"Test Data: {TEST_DATA_PATH}")

    # 1. Load Training Data
    all_data = []
    with open(DATA_PATH, 'r', encoding='utf-8', errors='replace') as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            ground_truth = row.get('人工修正後情感標籤', '').strip()
            comment = row.get('留言內容', '').strip()
            context = row.get('上下文', '').strip()
            
            if ground_truth and comment:
                all_data.append({
                    "original_index": i,
                    "text": comment,
                    "context": context,
                    "label": ground_truth
                })

    # 2. Load Test Data
    test_data = []
    if os.path.exists(TEST_DATA_PATH):
        with open(TEST_DATA_PATH, 'r', encoding='utf-8', errors='replace') as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader):
                ground_truth = row.get('人工修正後情感標籤', '').strip()
                comment = row.get('留言內容', '').strip()
                context = row.get('上下文', '').strip()
                
                if ground_truth and comment:
                    test_data.append({
                        "text": comment,
                        "context": context,
                        "label": ground_truth
                    })
        print(f"Total Test samples: {len(test_data)}")
    else:
        print(f"Warning: Test data not found at {TEST_DATA_PATH}")

    print(f"Total Training samples: {len(all_data)}")
    
    learned_rules = []
    history_log = []
    start_batch_index = 0

    # --- RESUME LOGIC ---
    if os.path.exists(LOG_FILE):
        try:
            with open(LOG_FILE, "r", encoding="utf-8") as f:
                history_log = json.load(f)
            
            if history_log:
                last_entry = history_log[-1]
                start_batch_index = last_entry.get("items_processed", 0)
                learned_rules = last_entry.get("rules_after", [])
                print(f"\\n⏩ Resuming from Item {start_batch_index} (Batch {last_entry.get('batch_id', 0) + 1})...")
                print(f"   Loaded {len(learned_rules)} existing rules.")
        except Exception as e:
            print(f"\\n⚠️ Failed to resume from log: {e}. Starting from scratch.")

    # 3. Iterate in Batches 
    for i in range(start_batch_index, len(all_data), BATCH_SIZE):
        batch_end_index = min(i+BATCH_SIZE, len(all_data))
        batch_id = (i // BATCH_SIZE) + 1
        print(f"\\n=== Training Batch {batch_id} (Items {i} to {batch_end_index}) ===")
        
        batch_data = all_data[i : batch_end_index]
        
        batch_suggestions = []
        detailed_history = []
        correct_count = 0
        total_count = 0
        
        his_filename = f"training_{batch_end_index}.json"
        his_path = os.path.join(HIS_DIR, his_filename)
        
        # --- Granular Resume Logic ---
        detailed_history = []
        processed_in_batch = 0
        
        if os.path.exists(his_path):
            try:
                with open(his_path, "r", encoding="utf-8") as f:
                    detailed_history = json.load(f)
                processed_in_batch = len(detailed_history)
                if processed_in_batch > 0:
                    print(f"   ⏩ Found existing batch history. Resuming after item {processed_in_batch}...")
            except:
                pass # corrupted file, start over

        # If starting fresh or corrupted, init file
        if processed_in_batch == 0:
             with open(his_path, "w", encoding="utf-8") as f:
                json.dump([], f, indent=4, ensure_ascii=False)

        old_rules = list(learned_rules)  # Snapshot for logging
        current_sys_prompt = get_system_prompt(learned_rules)

        # 4. Process Items ONE BY ONE (Strict 1-to-1 Mapping)
        for idx, item in enumerate(batch_data):
            # SKIP if already done
            if idx < processed_in_batch:
                # Update stats for accuracy calculation later? 
                # Ideally we should load stats but for simplicity let's just let accuracy be calculated on NEW items or full batch at end if we re-read.
                # To be safe, let's re-calculate stats from loaded history
                res_entry = detailed_history[idx]
                if res_entry.get("是否正確"): correct_count += 1
                total_count += 1
                continue

            # Construct Payload for exactly THIS item
            comments_payload = [{"id": 0, "text": item["text"]}]
            input_payload = {
                "context": item["context"], 
                "comments": comments_payload,
                "config": {"confidence_threshold": 0.7}
            }
            
            # Construct Prompt
            full_prompt = f"{current_sys_prompt}\n\nInput:\n{json.dumps(input_payload, ensure_ascii=False)}"
            
            print(f"  [Processing] Item {i + idx + 1}/{len(all_data)} ... ", end="", flush=True)

            # Call AI with timing
            start_time = time.time()
            resp_str = call_ollama(full_prompt)
            end_time = time.time()
            duration = end_time - start_time
            
            # Parse
            try:
                resp_json = json.loads(resp_str)
                results = resp_json.get("results", [])
                diagnostics = resp_json.get("diagnostics", {})
                
                # Collect suggestions
                if "suggested_prompt_improvements" in diagnostics:
                    for s in diagnostics["suggested_prompt_improvements"]:
                        if isinstance(s, str): batch_suggestions.append(s)
                
                # Check Result
                if results:
                    res = results[0]
                    prediction = normalize_label(res.get("sentiment", ""))
                    actual = normalize_label(item["label"])
                    
                    is_correct = (prediction == actual)
                    if is_correct: correct_count += 1
                    total_count += 1
                    
                    # Log with CHINESE keys
                    result_entry = {
                        "索引": item["original_index"],
                        "留言內容": item["text"],
                        "上下文": item["context"],
                        "預期標籤": actual,
                        "AI預測標籤": prediction,
                        "是否正確": is_correct,
                        "AI判斷理由": res.get("rationale", ""),
                        "關鍵字高亮": res.get("highlights", []),
                        "當前使用提示詞 (Current Prompt)": current_sys_prompt,  # Include current prompt
                        "處理時間": f"{duration:.2f}s",
                        "Timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    }
                    detailed_history.append(result_entry)
                    print(f"OK ({'Correct' if is_correct else 'Wrong'}) [{duration:.1f}s]")

                    # --- IMMEDIATE UPDATE ON ERROR ---
                    if not is_correct:
                        print("    [!] Error detected. Updating rules immediately...")
                        
                        # 1. Try to get suggestions from Diagnostics first
                        current_suggestions = []
                        if "suggested_prompt_improvements" in diagnostics:
                            for s in diagnostics["suggested_prompt_improvements"]:
                                if isinstance(s, str): current_suggestions.append(s)
                        
                        # 2. If no valid suggestions from diagnostics, FORCE external analysis (Feedback Loop)
                        if not current_suggestions:
                            print("    [!] Diagnostics empty. Forcing external error analysis...")
                            forced_rule = analyze_error(item, prediction, actual)
                            if forced_rule:
                                current_suggestions.append(forced_rule)

                        if current_suggestions:
                            # Update rules right now
                            learned_rules = consolidate_rules(learned_rules, current_suggestions)
                            # Update the prompt for the NEXT item
                            current_sys_prompt = get_system_prompt(learned_rules)
                            
                            result_entry["觸發更新"] = True
                            result_entry["更新後規則數"] = len(learned_rules)
                            result_entry["新增建議內容"] = current_suggestions
                            result_entry["更新後規則清單"] = learned_rules
                        else:
                            print("    [!] Failed to generate any suggestions.")

                else:
                    print("Error (No results)")

            except Exception as e:
                print(f"Error (JSON Parse: {e})")
                continue
            
            # Real-time writing
            with open(his_path, "w", encoding="utf-8") as f:
                json.dump(detailed_history, f, indent=4, ensure_ascii=False)

        # End of Batch Stats
        train_accuracy = correct_count / total_count if total_count > 0 else 0
        print(f"Batch {batch_id} Training Accuracy: {train_accuracy:.2%} ({correct_count}/{total_count})")
        
        # --- VALIDATION PHASE ---
        if test_data:
            # Validate with the FINAL prompt of this batch
            final_batch_prompt = get_system_prompt(learned_rules)
            test_accuracy, val_details = run_validation(final_batch_prompt, test_data)
            
            # 1. Save Detailed Validation History (New File per Batch)
            val_his_filename = f"validation_batch_{batch_id}.json"
            val_his_path = os.path.join(VAL_HIS_DIR, val_his_filename)
            with open(val_his_path, "w", encoding="utf-8") as f:
                json.dump(val_details, f, indent=4, ensure_ascii=False)

            # --- VALIDATION LOOPBACK (Learn from Validation Errors) ---
            print("  [AI] Learning from Validation Errors (Active Learning)...")
            val_suggestions = []
            for v_item in val_details:
                if not v_item.get("is_correct", False):
                    # Re-construct item format for analyze_error
                    err_item = {
                        "text": v_item["text"], 
                        "context": v_item.get("context", "")
                    }
                    new_rule = analyze_error(err_item, v_item["prediction"], v_item["expected"])
                    if new_rule:
                        val_suggestions.append(new_rule)
            
            if val_suggestions:
                print(f"  [AI] Generated {len(val_suggestions)} new rules from Validation Bad Cases.")
                learned_rules = consolidate_rules(learned_rules, val_suggestions)
            
            # 2. Log Summary to validation_log.json
            val_entry = {
                "batch_id": batch_id,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "test_accuracy": test_accuracy,
                "rules_count": len(learned_rules), # Update count after loopback
                "details_file": val_his_filename,
                "new_rules_from_val": len(val_suggestions) # Log this stat
            }
            
            # Read existing val log, append, write
            current_val_log = []
            if os.path.exists(VAL_LOG_FILE):
                try:
                    with open(VAL_LOG_FILE, "r", encoding="utf-8") as f:
                        current_val_log = json.load(f)
                except: pass
            
            current_val_log.append(val_entry)
            with open(VAL_LOG_FILE, "w", encoding="utf-8") as f:
                json.dump(current_val_log, f, indent=4, ensure_ascii=False)

        # Save Prompt (The "Corrected" Prompt for NEXT batch)
        final_prompt_content = get_system_prompt(learned_rules)
        prompt_filename = f"train_prompt_{batch_end_index}.txt"
        with open(os.path.join(OUTPUT_DIR, prompt_filename), "w", encoding="utf-8") as f:
            f.write(final_prompt_content)
        
        # Log TRAINING stats (removed test_accuracy)
        history_log.append({
            "batch_id": batch_id,
            "items_processed": batch_end_index,
            "train_accuracy": train_accuracy,
            "rules_count": len(learned_rules),
            "rules_before": old_rules,   
            "rules_after": learned_rules 
        })
        with open(LOG_FILE, "w", encoding="utf-8") as f:
            json.dump(history_log, f, indent=4, ensure_ascii=False)

    print("\\nTraining Complete!")

if __name__ == "__main__":
    try:
        run_training()
    except Exception:
        traceback.print_exc()
