
import json
import os
import requests
from auto_train import analyze_error, consolidate_rules, get_system_prompt, BASE_POLITICAL_KNOWLEDGE, OLLAMA_URL, MODEL_NAME

# Config
VAL_DETAILS_FILE = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb9 ollamam\val_his\validation_batch_4.json"
LOG_FILE = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb9 ollamam\training_log.json"
OUTPUT_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb9 ollamam\prompt"

def process_existing_errors():
    print(f"Loading errors from {VAL_DETAILS_FILE}...")
    
    with open(VAL_DETAILS_FILE, "r", encoding="utf-8") as f:
        val_details = json.load(f)

    # 1. Identify Errors
    errors = [item for item in val_details if not item.get("is_correct", False)]
    print(f"Found {len(errors)} errors out of {len(val_details)} items.")

    # 2. Load Existing Rules
    learned_rules = []
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            history = json.load(f)
            if history:
                learned_rules = history[-1].get("rules_after", [])
    print(f"Current Rules Count: {len(learned_rules)}")

    # 3. Analyze Errors & Generate Rules
    new_suggestions = []
    for i, err in enumerate(errors):
        print(f"Processing Error {i+1}/{len(errors)}...")
        
        # Construct item object for analyze_error
        item_obj = {
            "text": err["text"],
            "context": err.get("context", "")
        }
        
        rule = analyze_error(item_obj, err["prediction"], err["expected"])
        if rule:
            print(f"  -> Generated Rule: {rule}")
            new_suggestions.append(rule)

    # 4. Consolidate
    if new_suggestions:
        print(f"Consolidating {len(new_suggestions)} new suggestions...")
        updated_rules = consolidate_rules(learned_rules, new_suggestions)
        
        # 5. Save Back to Log (Append a "Fix" entry)
        # We need to update the LAST entry in log or append a new one?
        # Let's append a special entry to record this manual intervention.
        if os.path.exists(LOG_FILE):
             with open(LOG_FILE, "r", encoding="utf-8") as f:
                history = json.load(f)
        else:
            history = []

        last_batch_id = history[-1]["batch_id"] if history else 0
        
        fix_entry = {
            "batch_id": f"{last_batch_id}_fix",
            "items_processed": history[-1]["items_processed"] if history else 0,
            "train_accuracy": 0, # N/A
            "rules_count": len(updated_rules),
            "rules_before": learned_rules,
            "rules_after": updated_rules,
            "note": "Manual Validation Fix"
        }
        history.append(fix_entry)
        
        with open(LOG_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=4, ensure_ascii=False)
            
        # 6. Update Prompt File
        final_prompt = get_system_prompt(updated_rules)
        prompt_path = os.path.join(OUTPUT_DIR, f"train_prompt_manual_fix.txt")
        with open(prompt_path, "w", encoding="utf-8") as f:
            f.write(final_prompt)
            
        print("Done! Rules updated and saved.")
    else:
        print("No new rules generated.")

if __name__ == "__main__":
    process_existing_errors()
