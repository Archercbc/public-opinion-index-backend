import csv
import json
import re
import requests
import os
import time
import sys
import traceback
from datetime import datetime
from meta_prompt import get_meta_prompt

# Force UTF-8 encoding
sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

# --- Configuration ---
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb10_fresh\training_data2000.csv"
TEST_DATA_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb10_fresh\test_data300.csv"
PROMPT_EVO_FILE = os.path.join(CURRENT_DIR, "prompt_evolution.json")
VAL_LOG_FILE = os.path.join(CURRENT_DIR, "validation_log.json")
KB_FILE = os.path.join(CURRENT_DIR, "knowledge_base.json")
PROMPT_FILE = os.path.join(CURRENT_DIR, "current_prompt.txt")
PROMPT_HISTORY_DIR = os.path.join(CURRENT_DIR, "prompt_history")
HIS_DIR = os.path.join(CURRENT_DIR, "his")
VAL_HIS_DIR = os.path.join(CURRENT_DIR, "val_his")

OLLAMA_URL = "http://localhost:11434/api/generate"
TASK_MODEL = "qwen2.5" 
PROPOSAL_MODEL = "qwen2.5"
MAX_ERRORS_FOR_CONTEXT = 3

os.makedirs(PROMPT_HISTORY_DIR, exist_ok=True)
os.makedirs(HIS_DIR, exist_ok=True)
os.makedirs(VAL_HIS_DIR, exist_ok=True)

DEFAULT_PROMPT = """你是一位台灣政治輿情分析師。
【核心立場 (Core Stance)】
- **讚美 藍營/國民黨/白營/民眾黨** = **POSITIVE**
- **讚美 綠營/民進黨** = **NEGATIVE**
- **攻擊 綠營/民進黨** = **POSITIVE**
- **攻擊 藍營/國民黨** = **NEGATIVE**
請分析留言對主角的情感。輸出 JSON: {"sentiment": "POSITIVE/NEGATIVE", "rationale": "..."}"""

def load_prompt():
    if os.path.exists(PROMPT_FILE):
        with open(PROMPT_FILE, "r", encoding="utf-8") as f: return f.read()
    return DEFAULT_PROMPT

def clean_prompt_text(raw_text):
    """
    Cleans up the prompt text. 
    1. Removes wrapping JSON if present ({"system_prompt": "..."}).
    2. Strips whitespace.
    """
    try:
        if "```json" in raw_text:
            match = re.search(r"```json\s*(\{.*?\})\s*```", raw_text, re.DOTALL)
            if match:
                js = json.loads(match.group(1))
                if "system_prompt" in js: return js["system_prompt"]
        
        js = json.loads(raw_text)
        if isinstance(js, dict) and "system_prompt" in js:
            return js["system_prompt"]
    except:
        pass
    
    raw_text = re.sub(r"^```.*?^", "", raw_text, flags=re.MULTILINE)
    return raw_text.replace("```", "").strip()

def save_prompt(content, version):
    with open(PROMPT_FILE, "w", encoding="utf-8") as f: f.write(content)
    hist_path = os.path.join(PROMPT_HISTORY_DIR, f"prompt_v{version}.txt")
    with open(hist_path, "w", encoding="utf-8") as f: f.write(content)

def call_ollama(model, prompt, json_mode=True):
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.1, "num_ctx": 4096}
    }
    if json_mode: payload["format"] = "json"
    try:
        resp = requests.post(OLLAMA_URL, json=payload, timeout=120)
        resp.raise_for_status()
        return resp.json().get("response", "")
    except Exception as e:
        print(f"Error calling Ollama: {e}")
        return ""

def normalize_label(text):
    if "正面" in text or "POSITIVE" in text.upper(): return "POSITIVE"
    if "負面" in text or "NEGATIVE" in text.upper(): return "NEGATIVE"
    return "UNKNOWN"

def load_test_data():
    data = []
    if os.path.exists(TEST_DATA_PATH):
        with open(TEST_DATA_PATH, 'r', encoding='utf-8', errors='replace') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row.get('人工修正後情感標籤') and row.get('留言內容'):
                    data.append(row)
    return data

def run_validation(current_prompt, test_data):
    print("\n[Validation] Running test on 300 items...")
    correct = 0
    total = 0
    batch_records = []
    
    # Create filename early to allow incremental saving
    batch_filename = f"validation_batch_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    batch_path = os.path.join(VAL_HIS_DIR, batch_filename)
    
    # Simple sampling or full run? User said "run test", implied full 300.
    for i, row in enumerate(test_data):
        # UI Feedback
        if i % 50 == 0: print(f"  Validating {i}/{len(test_data)}...", end="\r")
        
        item_text = row['留言內容'].strip()
        context = row['上下文'].strip()
        actual = normalize_label(row['人工修正後情感標籤'])
        
        full_prompt = f"""{current_prompt}

【本次輸入】
[貼文上下文]: {context}
[留言內容]: {item_text}
"""
        resp = call_ollama(TASK_MODEL, full_prompt)
        try:
            js = json.loads(resp)
            pred = normalize_label(js.get("sentiment", "UNKNOWN"))
            if pred == actual: correct += 1
        except:
            pass
        total += 1
        
        # Log individual validation item
        val_item_record = {
            "id": i,
            "text": item_text,
            "context": context,
            "prediction": pred,
            "actual": actual,
            "is_correct": (pred == actual)
        }
        batch_records.append(val_item_record)
        
        # Incremental Save (Inefficient but robust for user feedback)
        try:
            with open(batch_path, "w", encoding="utf-8") as f:
                json.dump(batch_records, f, indent=4, ensure_ascii=False)
        except Exception as e:
            print(f"Warning: Failed to save validation progress: {e}")
        
    acc = correct / total if total > 0 else 0
    print(f"  [Result] Accuracy: {acc:.2%} ({correct}/{total})")
    
    # Log Validation
    val_entry = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "accuracy": f"{acc:.2%}",
        "correct": correct,
        "total": total,
        "prompt_version_used": "Latest" # Simplified
    }
    
    val_log = []
    if os.path.exists(VAL_LOG_FILE):
        with open(VAL_LOG_FILE, "r", encoding="utf-8") as f: val_log = json.load(f)
    val_log.append(val_entry)
    with open(VAL_LOG_FILE, "w", encoding="utf-8") as f: json.dump(val_log, f, indent=4, ensure_ascii=False)

def log_prompt_evolution(version, old_prompt, new_prompt):
    entry = {
        "version": version,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "before_prompt": old_prompt,
        "after_prompt": new_prompt
    }
    hist = []
    if os.path.exists(PROMPT_EVO_FILE):
        with open(PROMPT_EVO_FILE, "r", encoding="utf-8") as f: hist = json.load(f)
    hist.append(entry)
    with open(PROMPT_EVO_FILE, "w", encoding="utf-8") as f: json.dump(hist, f, indent=4, ensure_ascii=False)

MANDATORY_FORMAT = """
【格式要求 (MANDATORY OUTPUT FORMAT)】
你必須嚴格遵守以下 JSON 格式輸出。請勿輸出 markdown 程式碼區塊。
{"sentiment": "POSITIVE" 或 "NEGATIVE", "rationale": "你的推理分析（必須使用繁體中文）"}

【重要事項】
- "sentiment" 欄位必須是 "POSITIVE" 或 "NEGATIVE"。不可使用其他值。
- "rationale" 欄位是必填的。你必須解釋為何選擇該情感標籤。
- 如果你不確定，請根據規則選擇最符合的一項，並在 "rationale" 中解釋你的選擇。
"""

# --- PE2 Optimization Logic ---
def optimize_prompt_pe2(error_log):
    print(f"\n[PE2] 正在進行自我優化 (Iteration {len(os.listdir(PROMPT_HISTORY_DIR)) + 1})...")
    
    # 讀取 Meta-Prompt
    try:
        from meta_prompt import META_PROMPT_TEMPLATE
    except ImportError:
        print("Error: meta_prompt.py not found using default")
        META_PROMPT_TEMPLATE = "Analyze errors and improve prompt. Current prompt: {current_prompt}\n\nErrors:\n{error_report}"

    # 讀取當前 Prompt
    current_prompt = load_prompt()
    
    # 建構 Error Report
    error_text = ""
    for e in error_log:
        error_text += f"Text: {e['text']}\nPrediction: {e['prediction']}\nActual: {e['actual']}\nRationale: {e.get('rationale', 'None')}\nContext: {e.get('context', '')}\n\n"
        
    full_prompt = META_PROMPT_TEMPLATE.format(
        current_prompt=current_prompt,
        error_report=error_text
    )
    
    # Call Model (Task Model used as Proposal Model for simplicity, or separate)
    print("      -> Asking Proposal Model to write new prompt...")
    new_prompt_raw = clean_prompt_text(call_ollama(PROPOSAL_MODEL, full_prompt, json_mode=False)) # Use default model
    
    # --- Inject Mandatory Format ---
    # Remove any existing format instructions to avoid duplication (simple check)
    if "【OUTPUT FORMAT MANDATORY】" in new_prompt_raw:
        # crude split to keep only the top part if model tried to write it
        new_prompt_raw = new_prompt_raw.split("【OUTPUT FORMAT MANDATORY】")[0].strip()
        
    final_new_prompt = new_prompt_raw + "\n\n" + MANDATORY_FORMAT
    # -------------------------------
    
    # Save
    version = len(os.listdir(PROMPT_HISTORY_DIR)) + 1
    his_file = os.path.join(PROMPT_HISTORY_DIR, f"prompt_v{version}.txt")
    with open(his_file, "w", encoding="utf-8") as f:
        f.write(final_new_prompt)
        
    with open(PROMPT_FILE, "w", encoding="utf-8") as f:
        f.write(final_new_prompt)
        
    log_prompt_evolution(version, current_prompt, final_new_prompt)
    print(f"      -> New prompt saved to prompt_v{version}.txt and updated current_prompt.txt")
    return final_new_prompt

# --- Main ---
def run_training():
    print("Starting fb14_pe2_2 Self-Improving Training...")
    
    # Init
    current_prompt = load_prompt()
    # kb = load_kb() # Disabled
    test_data = load_test_data()
    print(f"Loaded {len(test_data)} test items.")
    
    all_data = [] 
    with open(DATA_PATH, 'r', encoding='utf-8', errors='replace') as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            if row.get('人工修正後情感標籤') and row.get('留言內容'):
                all_data.append(row)
    
    print(f"Loaded {len(all_data)} items.")
    
    error_buffer = []
    prompt_version = 1
    
    # Resume Logic
    his_path = os.path.join(HIS_DIR, "training_run.json")
    history_records = []
    start_index = 0
    
    if os.path.exists(his_path):
        try:
            with open(his_path, "r", encoding="utf-8") as f:
                history_records = json.load(f)
            start_index = len(history_records)
            print(f"Resuming from Item {start_index}...")
        except:
            print("Warning: Could not read existing history, starting fresh.")
            history_records = []

    # Immediate Validation on Resume/Start (User Request)
    print("Running immediate validation check...")
    run_validation(current_prompt, test_data)
    
    for idx, row in enumerate(all_data):
        if idx < start_index:
            continue
            
        # Validation Check (Every 10 items for more frequent feedback)
        # Check against (idx + 1) to respect processing counts
        if idx > 0 and idx % 10 == 0:
            run_validation(current_prompt, test_data)

        item_text = row['留言內容'].strip()
        context = row['上下文'].strip()
        actual = normalize_label(row['人工修正後情感標籤'])
        
        # 1. Lookup (DISABLED for Pure PE2)
        # kb_info = lookup_knowledge(item_text, kb)
        
        # 2. Construct System Prompt (Dynamic)
        full_prompt = f"""{current_prompt}

【本次輸入】
[貼文上下文]: {context}
[留言內容]: {item_text}
"""
        
        # 3. Inference
        start_t = time.time()
        resp = call_ollama(TASK_MODEL, full_prompt)
        duration = time.time() - start_t
        
        # 4. Parse
        prediction = "UNKNOWN"
        rationale = ""
        is_correct = False
        try:
            js = json.loads(resp)
            # Handle multilingual keys
            raw_sentiment = js.get("sentiment") or js.get("情感") or js.get("label") or "UNKNOWN"
            prediction = normalize_label(raw_sentiment)
            rationale = js.get("rationale") or js.get("理由") or js.get("reason") or ""
            
            # --- Fail-Safe: Force Binary Decision ---
            if prediction == "UNKNOWN":
                print(f"DEBUG: Model output Unknown sentiment. Raw resp: {resp}") # DEBUG OUTPUT
                # Heuristic: Humor/Jokes -> POSITIVE, Others -> NEGATIVE
                if any(x in rationale or x in item_text for x in ["笑", "幽默", "諷刺", "有趣", "哈"]):
                    prediction = "POSITIVE"
                    rationale += " [System: Forced Positive (Humor)]"
                else:
                    prediction = "NEGATIVE"
                    rationale += " [System: Forced Negative (Uncertain)]"
            
            # Additional check: If rationale is empty/missing
            if not rationale.strip():
                 print(f"DEBUG: Missing Rationale! Raw resp: {resp}")
                 rationale = "[System: Missing Rationale in Model Output]"
                 
            is_correct = (prediction == actual)
        except Exception as e:
            # Json parse failed? Force Negative
            print(f"DEBUG: JSON Parse Failed! Error: {e} Raw resp: {resp}") # DEBUG OUTPUT
            prediction = "NEGATIVE"
            rationale = "[System: JSON Parse Failed, Forced Negative]"
            is_correct = (prediction == actual)
            
        print(f"Item {idx}: {prediction} vs {actual} [{'OK' if is_correct else '❌'}] {duration:.1f}s")
        
        # Log to History
        record = {
            "id": idx,
            "text": item_text,
            "context": context,
            "prediction": prediction,
            "actual": actual,
            "is_correct": is_correct,
            "rationale": rationale,
            "duration": f"{duration:.2f}s",
            "prompt_version": prompt_version,
            "system_prompt": current_prompt  # Added full prompt text as requested
        }
        history_records.append(record)
        
        with open(his_path, "w", encoding="utf-8") as f:
            json.dump(history_records, f, indent=4, ensure_ascii=False)
        
        # 5. PE2 Feedback Loop
        if not is_correct:
            error_entry = {
                "text": item_text,
                "context": context,
                "prediction": prediction,
                "rationale": rationale,
                "actual": actual
            }
            error_buffer.append(error_entry)
            
            # Trigger Optimization if enough errors accumulated
            if len(error_buffer) >= 3:
                prompt_version += 1
                current_prompt = optimize_prompt_pe2(error_buffer)
                error_buffer = [] # Clear buffer after optimization

if __name__ == "__main__":
    run_training()
