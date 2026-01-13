import json
import os
import sys
import re
import requests

# Optimization settings
OLLAMA_API_URL = "http://localhost:11434/api/generate"
PROPOSAL_MODEL = "qwen2.5:latest"  # Or "gemini" if available/configured

FB13_HISTORY_FILE = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb13_pe2\his\training_run.json"
TARGET_PROMPT_FILE = "current_prompt.txt"

from meta_prompt import get_meta_prompt

def call_ollama(model, prompt):
    try:
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "temperature": 0.7
        }
        resp = requests.post(OLLAMA_API_URL, json=payload)
        resp.raise_for_status()
        return resp.json().get("response", "")
    except Exception as e:
        print(f"Error calling Ollama: {e}")
        return ""

def clean_prompt_text(raw_text):
    """
    Cleans up the prompt text. 
    1. Removes wrapping JSON if present ({"system_prompt": "..."}).
    2. Strips whitespace.
    """
    # Try to parse as JSON first
    try:
        # Sometimes it's a code block
        if "```json" in raw_text:
            match = re.search(r"```json\s*(\{.*?\})\s*```", raw_text, re.DOTALL)
            if match:
                js = json.loads(match.group(1))
                if "system_prompt" in js:
                    return js["system_prompt"]
        
        # Or just raw JSON
        js = json.loads(raw_text)
        if isinstance(js, dict) and "system_prompt" in js:
            return js["system_prompt"]
    except:
        pass
    
    # If not JSON, just return raw text (maybe stripped of markdown code blocks)
    raw_text = re.sub(r"^```.*?^", "", raw_text, flags=re.MULTILINE)
    raw_text = raw_text.replace("```", "").strip()
    return raw_text

def main():
    print("Bootstrapping fb14 from fb13 history...")
    
    if not os.path.exists(FB13_HISTORY_FILE):
        print(f"History file not found: {FB13_HISTORY_FILE}")
        return

    with open(FB13_HISTORY_FILE, "r", encoding="utf-8") as f:
        history = json.load(f)
        
    if not history:
        print("History empty.")
        return

    # 1. Get the last prompt used
    last_entry = history[-1]
    last_prompt_raw = last_entry.get("system_prompt", "")
    current_prompt = clean_prompt_text(last_prompt_raw)
    
    print(f"Recovered Last Prompt (Length: {len(current_prompt)})")
    
    # 2. Get recent errors (last 5 mistakes)
    errors = []
    for item in reversed(history):
        if not item["is_correct"]:
            err = {
                "text": item["text"],
                "prediction": item["prediction"],
                "rationale": item["rationale"],
                "actual": item["actual"],
                "context": item.get("context", "無法取得歷史上下文")
            }
            errors.append(err)
            if len(errors) >= 5:
                break
    
    print(f"Found {len(errors)} recent errors for optimization context.")
    
    # 3. Generate New Prompt
    print("Generating Optimized Initial Prompt for fb14...")
    meta_prompt = get_meta_prompt(current_prompt, errors)
    
    new_prompt = call_ollama(PROPOSAL_MODEL, meta_prompt)
    new_prompt = clean_prompt_text(new_prompt)
    
    if len(new_prompt) > 50:
        print("Success! Writing new prompt to current_prompt.txt")
        with open(TARGET_PROMPT_FILE, "w", encoding="utf-8") as f:
            f.write(new_prompt)
    else:
        print("Failed to generate valid prompt. Using recovered prompt.")
        with open(TARGET_PROMPT_FILE, "w", encoding="utf-8") as f:
            f.write(current_prompt)

if __name__ == "__main__":
    main()
