#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import os
import time
import ollama
import re
import subprocess
from datetime import datetime, timedelta

# ===== GPU 配置與檢測 =====
def get_all_gpus():
    gpus = []
    try:
        result = subprocess.run(
            ['nvidia-smi', '--query-gpu=index,name,memory.total,compute_cap', '--format=csv,noheader,nounits'],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            for line in result.stdout.strip().split('\n'):
                if line.strip():
                    parts = [p.strip() for p in line.split(',')]
                    if len(parts) >= 3:
                        gpus.append({
                            'index': int(parts[0]),
                            'name': parts[1],
                            'memory_mb': int(parts[2]) if parts[2].isdigit() else 0
                        })
    except: pass
    return gpus

def configure_gpu_for_ollama():
    gpus = get_all_gpus()
    if not gpus: return False, None
    best_gpu = sorted(gpus, key=lambda x: x['memory_mb'], reverse=True)[0]
    os.environ['CUDA_VISIBLE_DEVICES'] = str(best_gpu['index'])
    os.environ['OLLAMA_NUM_GPU'] = '1'
    os.environ['OLLAMA_GPU_LAYERS'] = '-1'
    return True, best_gpu

GPU_ENABLED, SELECTED_GPU = configure_gpu_for_ollama()
MINI_BATCH_SIZE = 15
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
USER_DATA_DIR = os.path.join(CURRENT_DIR, 'processed', 'user_data')
FINAL_DATA_DIR = os.path.join(CURRENT_DIR, 'processed', 'final_data')
os.makedirs(FINAL_DATA_DIR, exist_ok=True)

def parse_model_response(text, expected_count=None):
    cleaned = text.replace('```json', '').replace('```', '').strip()
    try:
        data = json.loads(cleaned)
        if isinstance(data, list): data = {"results": data}
        return data
    except:
        start = cleaned.find('{'); end = cleaned.rfind('}')
        if start != -1 and end != -1:
            try: return json.loads(cleaned[start:end+1])
            except: pass
        if '[' in cleaned and ']' in cleaned:
            try:
                start = cleaned.find('['); end = cleaned.rfind(']')
                return {"results": json.loads(cleaned[start:end+1])}
            except: pass
    raise ValueError("JSON parse failed")

def build_batch_prompt(users_batch, person_name, positive_party, negative_party):
    n_users = len(users_batch)
    lines = [f"請分析 {n_users} 位用戶對立委「{person_name}」罷免案的立場（label: POSITIVE/NEGATIVE）與情緒（emotion: anger, disgust, fear, surprise, joy, trust, anticipation, sadness）。", "回傳 JSON 格式: {\"results\": [{\"user\": \"...\", \"label\": \"...\", \"emotion\": \"...\"}]}"]
    for idx, (user_name, user_info, _) in enumerate(users_batch, start=1):
        # Extract content from user_info (which is the full dict)
        content_list = [c.get('留言內容', '') for c in user_info.get('comments', [])]
        content = "\n".join(content_list)[:800]
        lines.append(f"用戶 {idx}: {user_name}\n內容: {content}\n")
    return "\n".join(lines)

def analyze_users_batch_ollama(users_batch, person_name, positive_party, negative_party):
    prompt = build_batch_prompt(users_batch, person_name, positive_party, negative_party)
    
    analysis_results = []
    # Default fail state
    for u in users_batch:
        analysis_results.append({"user": u[0], "label": "Failed", "emotion": "Failed", "original_data": u[1]})

    for _ in range(3):
        try:
            response = ollama.chat(model='qwen2.5', messages=[{'role': 'user', 'content': prompt}], options={'temperature': 0.1})
            text = response['message']['content'] if isinstance(response, dict) else response.message.content
            parsed = parse_model_response(text, len(users_batch))['results']
            
            # Merge results with original data and rename to Chinese
            merged = []
            for p_res in parsed:
                # Find matching original user
                orig = next((u for u in users_batch if u[0] == p_res.get('user')), None)
                if orig:
                    # Create new dict with Chinese keys
                    chinese_res = {
                        "使用者": p_res.get('user'),
                        "情感標籤": p_res.get('label'),
                        "情緒": p_res.get('emotion'),
                        "原始資料": orig[1] # Store full original info
                    }
                    merged.append(chinese_res)
            
            if merged: return merged
        except: continue
        
    return [{"使用者": u[0], "情感標籤": "Failed", "情緒": "Failed", "原始資料": u[1]} for u in users_batch]

def run_batch(batch_index, batch_data, person_name):
    users_list = list(batch_data.keys())
    results = []
    # batch_data is now {user: full_info_dict}
    for i in range(0, len(users_list), MINI_BATCH_SIZE):
        # Tuple: (user_name, full_info, empty_list_for_something_else?)
        batch = [(u, batch_data[u], []) for u in users_list[i:i+MINI_BATCH_SIZE]]
        results.extend(analyze_users_batch_ollama(batch, person_name, "KMT", "DPP"))
    
    output_file = os.path.join(FINAL_DATA_DIR, f"{person_name}_使用者分析.json")
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

PERSON_NAME = "黃國昌" # Default

def main():
    analyze_legislators_emotions([PERSON_NAME])

def analyze_legislators_emotions(legislators):
    for leg in legislators:
        input_file = os.path.join(USER_DATA_DIR, f"{leg}_gemini_format.json")
        if not os.path.exists(input_file): continue
        with open(input_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        batch_data = {}
        for user, info in data.items():
            # Pass the full info object (containing 'comments' list)
            batch_data[user] = info
        
        run_batch(1, batch_data, leg)

if __name__ == "__main__":
    main()
