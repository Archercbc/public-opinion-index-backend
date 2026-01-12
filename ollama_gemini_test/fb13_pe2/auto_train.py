import csv
import json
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

OLLAMA_URL = "http://localhost:11434/api/generate"
TASK_MODEL = "qwen2.5" 
PROPOSAL_MODEL = "qwen2.5"
MAX_ERRORS_FOR_CONTEXT = 3

os.makedirs(PROMPT_HISTORY_DIR, exist_ok=True)
os.makedirs(HIS_DIR, exist_ok=True)

DEFAULT_PROMPT = """你是一位台灣政治輿情分析師。
【一般邏輯 (Core Stance)】
- **讚美 藍營/國民黨/白營/民眾黨** = **POSITIVE**
- **讚美 綠營/民進黨** = **NEGATIVE**
- **攻擊 綠營/民進黨** = **POSITIVE**
- **攻擊 藍營/國民黨** = **NEGATIVE**
請分析留言對主角的情感。輸出 JSON: {"sentiment": "POSITIVE/NEGATIVE", "rationale": "..."}"""

def load_prompt():
    if os.path.exists(PROMPT_FILE):
        with open(PROMPT_FILE, "r", encoding="utf-8") as f: return f.read()
    return DEFAULT_PROMPT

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

# --- PE2 Optimization Logic ---
def optimize_prompt_pe2(current_prompt, error_buffer, iteration):
    print(f"\n[PE2] 正在進行自我優化 (Iteration {iteration})...")
    
    # 1. Generate Meta Prompt
    meta_prompt = get_meta_prompt(current_prompt, error_buffer[:MAX_ERRORS_FOR_CONTEXT])
    
    # 2. Call Proposal Model
    print("      -> Asking Proposal Model to write new prompt...")
    new_prompt_text = call_ollama(PROPOSAL_MODEL, meta_prompt, json_mode=False)
    
    if len(new_prompt_text) > 50: # Basic validation
        print("      -> New prompt generated!")
        save_prompt(new_prompt_text, iteration)
        log_prompt_evolution(iteration, current_prompt, new_prompt_text)
        return new_prompt_text
    else:
        print("      -> Generation failed (too short). Keeping old prompt.")
        return current_prompt

# --- Main ---
def run_training():
    print("Starting fb13_pe2 Self-Improving Training...")
    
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
    history_records = []
    his_path = os.path.join(HIS_DIR, "training_run.json")
    
    for idx, row in enumerate(all_data):
        # Validation Check (Every 100 items)
        if idx > 0 and idx % 100 == 0:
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
            prediction = normalize_label(js.get("sentiment", "UNKNOWN"))
            rationale = js.get("rationale", "")
            is_correct = (prediction == actual)
        except:
            pass
            
        print(f"Item {idx}: {prediction} vs {actual} [{'OK' if is_correct else '❌'}] {duration:.1f}s")
        
        # Log to History
        record = {
            "id": idx,
            "text": item_text,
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
                current_prompt = optimize_prompt_pe2(current_prompt, error_buffer, prompt_version)
                error_buffer = [] # Clear buffer after optimization

if __name__ == "__main__":
    run_training()
