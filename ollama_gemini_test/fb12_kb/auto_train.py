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
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb10_fresh\training_data2000.csv"
TEST_DATA_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb10_fresh\test_data300.csv"
KB_FILE = os.path.join(CURRENT_DIR, "knowledge_base.json")

OUTPUT_DIR = os.path.join(CURRENT_DIR, "prompt")
HIS_DIR = os.path.join(CURRENT_DIR, "his")
VAL_HIS_DIR = os.path.join(CURRENT_DIR, "val_his")
LOG_FILE = os.path.join(CURRENT_DIR, "training_log.json")

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "qwen2.5"
BATCH_SIZE = 200

# Ensure output directories exist
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(HIS_DIR, exist_ok=True)
os.makedirs(VAL_HIS_DIR, exist_ok=True)

# --- KB Management ---
def load_kb():
    if os.path.exists(KB_FILE):
        with open(KB_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"terms": {}, "metadata": {"version": 0}}

def save_kb(kb):
    kb["metadata"]["last_updated"] = datetime.now().strftime("%Y-%m-%d")
    with open(KB_FILE, "w", encoding="utf-8") as f:
        json.dump(kb, f, indent=4, ensure_ascii=False)

def lookup_knowledge(text, kb):
    """
    Step 1: Scan text for known terms in the Knowledge Base.
    Returns a formatted string of definitions.
    """
    found_info = []
    # Sort terms by length (desc) to match longest terms first to prevent partial matches if needed,
    # or just simple iteration. Simple iteration is usually fine for this scale.
    for term, info in kb.get("terms", {}).items():
        if term in text:
            # Format: - [Term]: Meaning (Tendency)
            entry = f"- 【{term}】: {info['meaning']} (傾向: {info['sentiment_tendency']})"
            found_info.append(entry)
    
    if not found_info:
        return "無 (None)"
    return "\n".join(found_info)

# --- LLM Interaction ---
def call_ollama(prompt, model=MODEL_NAME):
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {
            "temperature": 0.1,
            "num_ctx": 2048,      # Reduced context window for speed
            "num_predict": 300    # Limit output length
        }
    }
    try:
        response = requests.post(OLLAMA_URL, json=payload, timeout=60) # Faster timeout
        response.raise_for_status()
        return response.json().get("response", "")
    except Exception as e:
        print(f"Error calling Ollama: {e}")
        return ""

def normalize_label(label_text):
    label_text = label_text.strip().upper()
    if "正面" in label_text or "POSITIVE" in label_text: return "POSITIVE"
    if "負面" in label_text or "NEGATIVE" in label_text: return "NEGATIVE"
    return "UNKNOWN"

def analyze_new_term(item, prediction, actual):
    """
    Step 4: Feedback Loop - Expand Knowledge Base
    If judgment failed, ask AI to identify the MISSING political slang/term.
    """
    print("    [AI] Analyzing Validation Error for KB Expansion...")
    
    prompt = f"""
    You are a Knowledge Base Manager for Taiwan Politics.
    We failed to correctly judge a comment's sentiment.
    
    Comment: "{item['text']}"
    Context: "{item.get('context','')}"
    
    Prediction: {prediction} (WRONG)
    Actual: {actual} (CORRECT)
    
    TASK: Identify ONE specific political term, slang, or nickname in the comment that is key to understanding the sentiment, but might be missing/misunderstood.
    
    Output strictly in this JSON format:
    {{
        "term": "The term (e.g., 綠共)",
        "meaning": "Definition (e.g., Pejorative for DPP)",
        "sentiment_tendency": "NEGATIVE toward DPP"
    }}
    
    If no specific term is the cause (just logic error), return null ({{}}).
    """
    
    resp = call_ollama(prompt)
    try:
        data = json.loads(resp)
        if data and "term" in data and data["term"]:
            # Basic validation
            if len(data["term"]) < 10: # Avoid capturing whole sentences
                return data
    except:
        pass
    return None

# --- Main Logic ---

def run_training():
    print("Starting fb12_kb Dynamic Knowledge Base Training...")
    
    # 1. Load Data
    all_data = []
    with open(DATA_PATH, 'r', encoding='utf-8', errors='replace') as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            if row.get('人工修正後情感標籤') and row.get('留言內容'):
                all_data.append({
                    "original_index": i,
                    "text": row['留言內容'].strip(),
                    "context": row['上下文'].strip(),
                    "label": row['人工修正後情感標籤'].strip()
                })
    print(f"Loaded {len(all_data)} items.")
    
    # 2. Load KB
    kb = load_kb()
    print(f"Loaded Knowledge Base with {len(kb.get('terms', {}))} terms.")

    # 3. Resume Logic (Simple Batch based)
    start_index = 0
    # Check if we can resume from log? For now, let's keep it simple or look at last file.
    # (Simplified for fb12 start)
    
    # 4. Processing Loop
    correct_count = 0
    total_count = 0
    
    # Init history file for this run
    his_path = os.path.join(HIS_DIR, "training_run.json")
    history_records = []
    
    for idx, item in enumerate(all_data):
        # Batch Control (Optional, just running continuous for now)
        if idx % 10 == 0:
             print(f"Processing {idx}/{len(all_data)}...", end="\r")

        # Step 1: Lookup
        kb_context = lookup_knowledge(item["text"], kb)
        
        # Step 2: Judge
        sys_prompt = f"""
你是一位台灣政治輿情分析師。請根據「已知術語」與「留言內容」判斷情感。

【已知術語 (Knowledge Base Context)】
{kb_context}

【判斷規則】
1. **罷免案特殊邏輯 (Recall Logic)**：
   - 若貼文主題涉及「罷免謝國樑」或「罷免國民黨立委」：
     - **支持罷免/拆樑** = 攻擊被罷免人(藍營) = **NEGATIVE**
     - **反對罷免/固樑** = 支持被罷免人(藍營) = **POSITIVE**
     - **攻擊民進黨/青鳥** = 反對罷免方 = **POSITIVE** (敵人的敵人)
2. **一般邏輯 (General Logic - Core Stance)**：
   - **讚美 藍營/國民黨/白營/民眾黨** = **POSITIVE** (藍白盟友)
   - **讚美 綠營/民進黨** = **NEGATIVE**
   - **攻擊 綠營/民進黨/執政黨/政府** = (反對負面) = **POSITIVE**
   - **攻擊 藍營/國民黨/白營/民眾黨/被罷免者** = (反對正面) = **NEGATIVE**
   - 若留言攻擊「貼文主角的對手」，則對主角為 POSITIVE。

【輸入】
- 貼文上下文: {item['context']}
- 留言內容: {item['text']}

【輸出格式 JSON】
{{
  "sentiment": "POSITIVE 或 NEGATIVE",
  "rationale": "簡短理由"
}}
"""
        start_time = time.time()
        resp_str = call_ollama(sys_prompt)
        duration = time.time() - start_time
        
        # Step 3: Parse & Check
        is_correct = False
        prediction = "UNKNOWN"
        rationale = ""
        
        try:
            res_json = json.loads(resp_str)
            prediction = normalize_label(res_json.get("sentiment", "UNKNOWN"))
            rationale = res_json.get("rationale", "")
            actual = normalize_label(item["label"])
            
            is_correct = (prediction == actual)
            if is_correct: correct_count += 1
            total_count += 1
            
            # Print status
            print(f"Item {idx}: {prediction} vs {actual} -> {'OK' if is_correct else '❌'} [{duration:.2f}s]")
            
        except:
            print(f"Error parsing Item {idx}")
            continue

        # Step 4: Feedback (Expand KB)
        new_term_added = False
        if not is_correct and idx < 1000: # Limit learning to first 1000 to avoid drift? or keep it valid
            new_term_data = analyze_new_term(item, prediction, actual)
            if new_term_data:
                term = new_term_data["term"]
                if term not in kb["terms"]:
                    print(f"      [+] New Term Learned: {term} -> {new_term_data['meaning']}")
                    kb["terms"][term] = {
                        "meaning": new_term_data["meaning"],
                        "sentiment_tendency": new_term_data["sentiment_tendency"],
                        "implied_support": []
                    }
                    save_kb(kb) # Save immediately
                    new_term_added = True

        # Log
        record = {
            "id": idx,
            "text": item["text"],
            "kb_context": kb_context,
            "prediction": prediction,
            "actual": actual,
            "is_correct": is_correct,
            "rationale": rationale,
            "duration": f"{duration:.2f}s",
            "new_term": new_term_data if new_term_added else None
        }
        history_records.append(record)
        
        # Periodic Save (Every 1 item for debug)
        if True: # idx % 10 == 0:
            with open(his_path, "w", encoding="utf-8") as f:
                json.dump(history_records, f, indent=4, ensure_ascii=False)
                
            # Print stats
            if total_count > 0:
                acc = correct_count / total_count
                print(f"Stats: {correct_count}/{total_count} ({acc:.2%}) - KB Size: {len(kb['terms'])}")

if __name__ == "__main__":
    run_training()
