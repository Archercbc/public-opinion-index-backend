"""
ProTeGi-based Prompt Optimization System
基於 ProTeGi 技術的提示詞優化系統

核心改進:
1. 文字梯度生成 (Textual Gradients)
2. Beam Search 平行探索
3. UCB Bandit 智慧選擇
4. 分層錯誤抽樣 (Stratified Sampling)
"""

import pandas as pd
import json
import os
import google.generativeai as genai
from dotenv import load_dotenv
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm
import datetime
import random
import numpy as np

# --- Configuration ---
BASE_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification"
DATA_DIR = os.path.join(BASE_DIR, "data-prote")
TRAIN_CSV = os.path.join(BASE_DIR, "training_data_clean2300.csv")
TEST_CSV = os.path.join(BASE_DIR, "..", "VVVV", "test_data1300.csv")

# Load API Keys
load_dotenv(os.path.join(os.path.dirname(BASE_DIR), ".env"))
api_keys_str = os.getenv("GEMINI_API_KEYS")
API_KEYS = api_keys_str.split(',') if api_keys_str else []
print(f"[INFO] Loaded {len(API_KEYS)} API Keys")

# API Rotation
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
    api_key = get_next_api_key()
    genai.configure(api_key=api_key)
    return genai.GenerativeModel("gemini-2.0-flash")

MODEL_NAME = "gemini-2.0-flash"
MAX_RETRIES = 3
MAX_WORKERS = 4  # 平衡速度與穩定性

# ProTeGi Parameters
NUM_ROUNDS = 10          # ProTeGi 輪次
MINIBATCH_SIZE = 80      # 每輪訓練樣本數（與 Round 3 訓練條件一致）
BEAM_SIZE_INIT = 3       # 初始 Beam Size
BEAM_WIDTH = 4           # Beam Search 寬度（每輪保留的候選數）
NUM_GRADIENTS = 4        # 每次生成4個文字梯度
MC_VARIANTS = 2          # 每個候選生成2個變體

# --- JSON Logger ---
class ProTeGiLogger:
    """
    記錄 ProTeGi 優化過程中所有 LLM 調用和 Prompt 使用情況
    資料分離存儲到不同文件
    """
    def __init__(self, base_dir):
        self.base_dir = base_dir
        os.makedirs(base_dir, exist_ok=True)
        os.makedirs(os.path.join(base_dir, "prompts"), exist_ok=True)
        
        # 分離的資料文件路徑
        self.api_calls_path = os.path.join(base_dir, "api_calls.json")
        self.stage_logs_path = os.path.join(base_dir, "stage_logs.json")
        self.stats_path = os.path.join(base_dir, "stats.json")
        self.prompt_history_path = os.path.join(base_dir, "prompt_history.json")
        
        # 資料結構
        self.logs = []
        self.call_count = 0
        self.stage_logs = []
        self.prompt_history = []
        self.prompt_file_count = 0
    
    def log_llm_call(self, stage, round_num, beam_idx, input_prompt, output_text, metadata=None):
        """
        記錄單次 LLM 調用
        """
        self.call_count += 1
        
        log_entry = {
            "call_id": self.call_count,
            "timestamp": datetime.datetime.now().isoformat(),
            "stage": stage,
            "round": round_num,
            "beam_index": beam_idx,
            "input_prompt": input_prompt,
            "output": output_text,
            "input_length": len(input_prompt),
            "output_length": len(output_text),
            "metadata": metadata or {}
        }
        
        self.logs.append(log_entry)
        
        # 每 10 次呼叫儲存一次
        if self.call_count % 10 == 0:
            self.save_api_calls()
    
    def save_api_calls(self):
        """儲存 API 調用記錄"""
        with open(self.api_calls_path, 'w', encoding='utf-8') as f:
            json.dump(self.logs, f, ensure_ascii=False, indent=2)
    
    def log_stage(self, stage_type, round_num, beam_idx, status, metadata=None):
        """
        記錄優化階段資訊
        """
        stage_entry = {
            "timestamp": datetime.datetime.now().isoformat(),
            "stage_type": stage_type,
            "round": round_num,
            "beam_index": beam_idx,
            "status": status,
            "metadata": metadata or {}
        }
        
        self.stage_logs.append(stage_entry)
        
        # 每 5 次記錄才保存一次
        if len(self.stage_logs) % 5 == 0:
            self.save_stage_logs()
    
    def save_stage_logs(self):
        """儲存階段記錄"""
        with open(self.stage_logs_path, 'w', encoding='utf-8') as f:
            json.dump(self.stage_logs, f, ensure_ascii=False, indent=2)
    
    def log_prompt(self, prompt_type, round_num, beam_idx, prompt_content, metadata=None):
        """
        記錄生成的提示詞，保存為 txt 文件
        
        Args:
            prompt_type: 提示詞類型 (initial/gradient_edited/mc_variant/best_of_round)
            round_num: 當前輪次
            beam_idx: Beam 索引
            prompt_content: 完整提示詞內容
            metadata: 額外資訊（完整保存，不截斷）
        """
        self.prompt_file_count += 1
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # 生成文件名
        filename = f"prompt_{self.prompt_file_count:04d}_r{round_num}_b{beam_idx}_{prompt_type}_{timestamp}.txt"
        filepath = os.path.join(self.base_dir, "prompts", filename)
        
        # 保存完整提示詞到 txt 文件
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(f"=== Prompt Information ===\n")
            f.write(f"Type: {prompt_type}\n")
            f.write(f"Round: {round_num}\n")
            f.write(f"Beam Index: {beam_idx}\n")
            f.write(f"Timestamp: {timestamp}\n")
            f.write(f"Length: {len(prompt_content)} characters\n")
            
            # 完整保存 metadata
            if metadata:
                f.write(f"\n=== Metadata ===\n")
                for key, value in metadata.items():
                    f.write(f"{key}: {value}\n")
            
            f.write(f"\n=== Prompt Content ===\n")
            f.write(prompt_content)
        
        # 保存索引到 prompt_history
        prompt_entry = {
            "prompt_id": self.prompt_file_count,
            "timestamp": timestamp,
            "prompt_type": prompt_type,
            "round": round_num,
            "beam_index": beam_idx,
            "filename": filename,
            "filepath": filepath,
            "prompt_length": len(prompt_content),
            "metadata": metadata or {}
        }
        
        self.prompt_history.append(prompt_entry)
        
        # 每 3 個提示詞就保存一次索引
        if len(self.prompt_history) % 3 == 0:
            self.save_prompt_history()
    
    def save_prompt_history(self):
        """儲存提示詞歷史索引"""
        with open(self.prompt_history_path, 'w', encoding='utf-8') as f:
            json.dump(self.prompt_history, f, ensure_ascii=False, indent=2)
    
    def get_stats(self):
        """獲取統計資訊"""
        stage_counts = {}
        for log in self.logs:
            stage = log['stage']
            stage_counts[stage] = stage_counts.get(stage, 0) + 1
        
        return {
            "total_llm_calls": self.call_count,
            "total_stages": len(self.stage_logs),
            "total_prompts_generated": len(self.prompt_history),
            "stage_breakdown": stage_counts,
            "total_input_chars": sum(log['input_length'] for log in self.logs),
            "total_output_chars": sum(log['output_length'] for log in self.logs)
        }
    
    def save_stats(self):
        """儲存統計資訊"""
        stats = self.get_stats()
        with open(self.stats_path, 'w', encoding='utf-8') as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)
    
    def save_all(self):
        """保存所有資料"""
        self.save_api_calls()
        self.save_stage_logs()
        self.save_prompt_history()
        self.save_stats()
        print(f"[SAVE] All logs saved to {self.base_dir}")

# 初始化全局 Logger
logger = ProTeGiLogger(os.path.join(DATA_DIR))

# --- Minimal Baseline Prompt (為 ProTeGi 優化設計) ---
def build_initial_prompt():
    """
    構建初始提示詞 - 改進+擴充優化版本
    使用最佳泛化提示詞（Round 6: 測試集 74%）作為基礎
    """
    # 使用 HIS_R6_BEST_GEN/Round 6 的最佳泛化提示詞（測試集 74%）
    best_prompt_path = os.path.join(DATA_DIR, "HIS_R6_BEST_GEN", "protegi_round_6_acc_0.6000.txt")
    
    if os.path.exists(best_prompt_path):
        print(f"   [INIT] 🎯 Loading Round 6 (Best Generalization: Test 74%)")
        with open(best_prompt_path, 'r', encoding='utf-8') as f:
            content = f.read()
            # 提取 <PROMPT> 和 </PROMPT> 之間的內容
            if '<PROMPT>' in content and '</PROMPT>' in content:
                start = content.find('<PROMPT>') + len('<PROMPT>')
                end = content.find('</PROMPT>')
                prompt = content[start:end].strip()
                print(f"   [INIT] ✅ Loaded {len(prompt)} chars from R6 (generalization focus)")
                print(f"   [INIT] 🎯 Target: Improve training acc while keeping generalization")
                return prompt
            else:
                # 如果沒有標籤，直接使用整個文件內容
                print(f"   [INIT] ⚠️  No tags found, using entire file")
                return content.strip()
    
    # 如果找不到，報錯
    print(f"   [INIT] ❌ ERROR: Best prompt not found at {best_prompt_path}")
    print(f"   [INIT] Please check HIS2 directory")
    raise FileNotFoundError(f"Best prompt not found: {best_prompt_path}")


# --- ProTeGi Core Components ---

# 1. Gradient Generation Prompt (∇ Prompt) - 改進+擴充版本
GRADIENT_PROMPT_TEMPLATE = """
你是一位提示詞優化專家。我正在優化一個政治情感分析的提示詞。

【當前提示詞】
{current_prompt}

【錯誤案例】
以下是使用當前提示詞時出現的錯誤案例:
{error_cases}

【任務】
請分析為什麼這個提示詞會在上述案例中出錯,並提供 {num_gradients} 個**改進與擴充建議**。

**核心原則 - 改進+擴充並重**：
- ✅ **改進**：如果現有規則錯誤或不精確，要修正它
- ✅ **擴充**：如果缺少某些規則或案例，要添加它
- 🎯 **目標**：提示詞應該變得更準確、更全面、更長

**每個建議應包含**：
1. **問題診斷**：
   - 是「錯誤規則」（現有規則有問題）還是「缺失規則」（沒有相關規則）？
   - 具體錯在哪裡？或缺少什麼？

2. **改進/擴充方向**：
   - 如果是錯誤規則：如何**修正**這個規則？
   - 如果是缺失規則：需要**添加**什麼新規則或章節？
   - 是否需要添加錯誤案例庫？

請用 <GRADIENT> 和 </GRADIENT> 包裹每個建議。

**範例 1 - 改進錯誤規則**:
<GRADIENT>
問題診斷: [錯誤規則] 提示詞說「批評民進黨 = 反對罷免」，但實際上批評民進黨的人可能支持罷免陳柏惟。
改進方向: 修正此規則為「批評民進黨 ≠ 自動判定為反對罷免，需結合其他線索」。添加判斷邏輯：檢查是否有明確的罷免立場表達。
</GRADIENT>

**範例 2 - 擴充缺失規則**:
<GRADIENT>
問題診斷: [缺失規則] 提示詞沒有處理「諷刺性讚美」的規則。
擴充方向: 添加新章節「諷刺識別」，包含：1) 語氣不一致檢測（如「真棒呢」「厲害了」），2) 誇張修飾詞識別，3) 反諷案例庫（添加 3-5 個具體案例）。
</GRADIENT>
"""

# 2. Edit Prompt Template (δ Prompt) - 改進+擴充版本
EDIT_PROMPT_TEMPLATE = """
你是一位提示詞優化專家。請根據以下資訊**改進並擴展**提示詞。

【當前提示詞】
{current_prompt}

【錯誤案例】
{error_cases}

【改進與擴充建議(文字梯度)】
{textual_gradient}

【任務】
請生成 1 個**改進且擴展後**的提示詞。

**核心要求 - 改進+擴充並重**：
1. ✅ **修正**：如果梯度指出某規則錯誤，請**修改**該規則（不是刪除）
2. ✅ **擴充**：如果梯度指出缺少規則，請**添加**新規則或章節
3. ✅ **保留**：未被指出問題的規則，全部保留
4. ✅ **強化**：添加具體的錯誤案例來輔助判斷
5. ❌ **避免**：不要刪除整個章節，不要過度簡化

**編輯策略**：
- **改進型梯度**（[錯誤規則]）：
  → 找到對應的錯誤規則，**修正**其邏輯或表述
  → 在該規則旁添加「注意事項」或「例外情況」

- **擴充型梯度**（[缺失規則]）：
  → 在適當位置**插入新章節**或新規則
  → 添加 2-3 個具體案例來說明這個新規則

- **案例庫**：
  → 如果提示詞有錯誤案例庫，擴充它
  → 如果沒有，考慮添加一個「常見錯誤案例」章節

**最終結果應該**：
- ✅ 比原提示詞**更長**（添加了新規則和案例）
- ✅ 比原提示詞**更準確**（修正了錯誤規則）
- ✅ 能處理**更多情況**（既修正舊問題，也覆蓋新情況）

請用 <PROMPT> 和 </PROMPT> 包裹新提示詞。
"""

# 3. Monte Carlo Variant Prompt
MC_VARIANT_PROMPT = """
請為以下提示詞生成 {num_variants} 個語意相同但表達不同的變體。

【原始提示詞】
{prompt}

要求:
1. 保持核心邏輯不變
2. 用詞和結構可以調整
3. 長度相近

請用 <VARIANT> 和 </VARIANT> 包裹每個變體。
"""


# --- Helper Functions ---

def load_data():
    """載入訓練資料"""
    print(f"[INFO] Loading training dataset from {TRAIN_CSV}...")
    df = pd.read_csv(TRAIN_CSV)
    df = df.dropna(subset=['留言內容', '人工修正後情感標籤'])
    print(f"   Loaded {len(df)} training rows.")
    return df.to_dict('records')

def load_test_data():
    """載入測試資料"""
    print(f"[INFO] Loading test dataset from {TEST_CSV}...")
    df = pd.read_csv(TEST_CSV)
    df = df.dropna(subset=['留言內容', '人工修正後情感標籤'])
    print(f"   Loaded {len(df)} test rows.")
    return df.to_dict('records')


def stratified_sample_errors(errors, max_errors=24):  # 從 20 增加到 24
    """
    分層抽樣錯誤案例
    確保 False Positives 和 False Negatives 平衡
    """
    if len(errors) <= max_errors:
        return errors
    
    fp_errors = [e for e in errors if e['pred'] == 'POSITIVE']
    fn_errors = [e for e in errors if e['pred'] == 'NEGATIVE']
    
    target_per_class = max_errors // 2
    sampled_fp = random.sample(fp_errors, min(len(fp_errors), target_per_class))
    remaining_slots = max_errors - len(sampled_fp)
    sampled_fn = random.sample(fn_errors, min(len(fn_errors), remaining_slots))
    
    sampled = sampled_fp + sampled_fn
    random.shuffle(sampled)
    
    print(f"   [STRATIFIED] {len(sampled_fp)} FP + {len(sampled_fn)} FN = {len(sampled)} errors")
    return sampled


def format_error_cases(errors):
    """格式化錯誤案例為文字"""
    lines = []
    for i, e in enumerate(errors, 1):
        lines.append(f"案例 {i}:")
        lines.append(f"  文字: {e['text'][:100]}...")
        lines.append(f"  正確標籤: {e['gold']}")
        lines.append(f"  預測標籤: {e['pred']}")
        lines.append(f"  理由: {e.get('rationale', 'N/A')}")
        lines.append("")
    return "\n".join(lines)


def extract_tags(text, tag_name):
    """從文字中提取標籤內容"""
    import re
    pattern = f"<{tag_name}>(.*?)</{tag_name}>"
    matches = re.findall(pattern, text, re.DOTALL)
    return [m.strip() for m in matches]


# --- ProTeGi Core Functions ---

def generate_textual_gradients(current_prompt, errors, num_gradients=4):
    """
    生成文字梯度 (Textual Gradients) - 累積式版本
    """
    print(f"   [GRADIENT] Generating {num_gradients} textual gradients...")
    
    # 分層抽樣錯誤 - 使用更多案例以支持累積增長
    sampled_errors = stratified_sample_errors(errors, max_errors=24)  # 從 16 增加到 24
    error_text = format_error_cases(sampled_errors)
    
    # 構建梯度生成提示詞
    prompt = GRADIENT_PROMPT_TEMPLATE.format(
        current_prompt=current_prompt,
        error_cases=error_text,
        num_gradients=num_gradients
    )
    
    # 呼叫 LLM
    for attempt in range(MAX_RETRIES):
        try:
            model = get_model()
            response = model.generate_content(
                prompt,
                generation_config=genai.types.GenerationConfig(
                    candidate_count=1,
                    max_output_tokens=2048,
                    temperature=0.8
                ),
                request_options={"timeout": 60}
            )
            
            # 記錄到 JSON
            logger.log_llm_call(
                stage="gradient_generation",
                round_num=-1,  # 在 protegi_optimize 中會更新
                beam_idx=-1,
                input_prompt=prompt,
                output_text=response.text,
                metadata={
                    "num_errors_sampled": len(sampled_errors),
                    "target_gradients": num_gradients
                }
            )
            
            # 提取梯度
            gradients = extract_tags(response.text, "GRADIENT")
            
            if len(gradients) >= num_gradients:
                print(f"   [GRADIENT] Generated {len(gradients)} gradients")
                return gradients[:num_gradients]
            else:
                print(f"   [WARN] Only got {len(gradients)} gradients, retrying...")
                continue
                
        except Exception as e:
            print(f"   [ERROR] Gradient generation failed: {e}")
            if attempt < MAX_RETRIES - 1:
                wait_time = 10 * (2 ** attempt)  # 指數退避：10, 20, 40 秒
                print(f"   [RETRY] Waiting {wait_time}s before retry...")
                time.sleep(wait_time)
                continue
            else:
                return []
    
    return []


def edit_prompt_with_gradient(current_prompt, errors, gradient):
    """
    根據文字梯度編輯提示詞
    """
    sampled_errors = stratified_sample_errors(errors, max_errors=8)
    error_text = format_error_cases(sampled_errors)
    
    prompt = EDIT_PROMPT_TEMPLATE.format(
        current_prompt=current_prompt,
        error_cases=error_text,
        textual_gradient=gradient
    )
    
    for attempt in range(MAX_RETRIES):
        try:
            model = get_model()
            response = model.generate_content(
                prompt,
                generation_config=genai.types.GenerationConfig(
                    candidate_count=1,
                    max_output_tokens=4096,
                    temperature=0.7
                ),
                request_options={"timeout": 60}
            )
            
            # 記錄到 JSON
            logger.log_llm_call(
                stage="prompt_editing",
                round_num=-1,
                beam_idx=-1,
                input_prompt=prompt,
                output_text=response.text,
                metadata={
                    "gradient": gradient[:200] + "...",  # 只記錄前200字
                    "num_errors_sampled": len(sampled_errors)
                }
            )
            
            new_prompts = extract_tags(response.text, "PROMPT")
            
            if new_prompts:
                new_prompt = new_prompts[0]
                # 記錄生成的新提示詞（完整保存梯度內容）
                logger.log_prompt(
                    prompt_type="gradient_edited",
                    round_num=-1,  # 會在主循環中更新
                    beam_idx=-1,
                    prompt_content=new_prompt,
                    metadata={
                        "gradient_full": gradient  # 完整保存，不截斷
                    }
                )
                return new_prompt
            else:
                print(f"   [WARN] No prompt extracted, retrying...")
                continue
                
        except Exception as e:
            print(f"   [ERROR] Edit failed: {e}")
            if attempt < MAX_RETRIES - 1:
                wait_time = 8 * (2 ** attempt)  # 指數退避：8, 16, 32 秒
                print(f"   [RETRY] Waiting {wait_time}s before retry...")
                time.sleep(wait_time)
                continue
            else:
                return current_prompt
    
    return current_prompt


def generate_mc_variants(prompt, num_variants=2):
    """
    Monte Carlo 擴展: 生成語意相似的變體
    """
    mc_prompt = MC_VARIANT_PROMPT.format(
        prompt=prompt,
        num_variants=num_variants
    )
    
    for attempt in range(MAX_RETRIES):
        try:
            model = get_model()
            response = model.generate_content(
                mc_prompt,
                generation_config=genai.types.GenerationConfig(
                    candidate_count=1,
                    max_output_tokens=4096,
                    temperature=0.9  # 高溫度增加多樣性
                ),
                request_options={"timeout": 60}
            )
            
            # 記錄到 JSON
            logger.log_llm_call(
                stage="mc_variant",
                round_num=-1,
                beam_idx=-1,
                input_prompt=mc_prompt,
                output_text=response.text,
                metadata={
                    "base_prompt_length": len(prompt),
                    "num_variants": num_variants
                }
            )
            
            variants = extract_tags(response.text, "VARIANT")
            
            if variants:
                # 記錄生成的變體
                for i, variant in enumerate(variants[:num_variants]):
                    logger.log_prompt(
                        prompt_type="mc_variant",
                        round_num=-1,
                        beam_idx=-1,
                        prompt_content=variant,
                        metadata={
                            "variant_index": i,
                            "total_variants": len(variants)
                        }
                    )
                return variants[:num_variants]
            else:
                return []
                
        except Exception as e:
            print(f"   [ERROR] MC variant generation failed: {e}")
            if attempt < MAX_RETRIES - 1:
                wait_time = 5 * (2 ** attempt)  # 指數退避：5, 10, 20 秒
                print(f"   [RETRY] Waiting {wait_time}s before retry...")
                time.sleep(wait_time)
                continue
            else:
                return []
    
    return []


# --- Evaluation ---

def predict_single(prompt, row):
    """單筆預測"""
    text = row['留言內容']
    context = row['上下文'] if pd.notna(row['上下文']) else ""
    full_prompt = f"{prompt}\n\n[上下文]: {context}\n[留言]: {text}\n"
    
    for attempt in range(MAX_RETRIES):
        try:
            model = get_model()
            response = model.generate_content(
                full_prompt,
                request_options={'timeout': 60}
            )
            text_resp = response.text.strip()
            
            # 提取 JSON
            if "```json" in text_resp:
                json_str = text_resp.split("```json")[1].split("```")[0]
            elif "```" in text_resp:
                json_str = text_resp.split("```")[1].split("```")[0]
            else:
                json_str = text_resp
            
            pred = json.loads(json_str)
            
            # 記錄 API 返回的 JSON
            logger.log_llm_call(
                stage="prediction",
                round_num=-1,
                beam_idx=-1,
                input_prompt=full_prompt[:500] + "...",  # 只記錄前 500 字
                output_text=json_str,
                metadata={
                    "text_preview": text[:100],
                    "predicted_label": pred.get("Label", "UNKNOWN")
                }
            )
            
            return {
                "Label": pred.get("Label", "UNKNOWN"),
                "Rationale": pred.get("Rationale", "No rationale")
            }
            
        except Exception as e:
            if "429" in str(e):
                time.sleep(2 * (2 ** attempt))
                continue
            else:
                return {"Label": "ERROR", "Rationale": str(e)}
    
    return {"Label": "ERROR", "Rationale": "Max retries"}


def evaluate_prompt(prompt, dataset, sample_size=None):
    """
    評估提示詞性能
    """
    if sample_size:
        dataset = random.sample(dataset, min(sample_size, len(dataset)))
    
    correct = 0
    errors = []
    
    print(f"   [EVAL] Testing on {len(dataset)} samples...")
    
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {
            executor.submit(predict_single, prompt, row): (idx, row)
            for idx, row in enumerate(dataset)
        }
        
        for future in tqdm(as_completed(futures), total=len(dataset), desc="   Evaluating"):
            idx, row = futures[future]
            try:
                pred = future.result()
                gold = row['人工修正後情感標籤']
                
                if pred['Label'] == gold:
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
            except Exception as e:
                print(f"   [ERROR] Eval error: {e}")
    
    accuracy = correct / len(dataset) if len(dataset) > 0 else 0
    return accuracy, errors


# --- UCB Bandit Selection ---

class UCBBandit:
    """
    Upper Confidence Bound (UCB) Bandit Algorithm
    用於智慧選擇候選提示詞
    """
    def __init__(self, candidates, c=2.0):
        self.candidates = candidates
        self.scores = {i: [] for i in range(len(candidates))}
        self.c = c  # exploration constant
    
    def get_ucb_scores(self):
        """計算 UCB 分數"""
        total_tests = sum(len(scores) for scores in self.scores.values())
        ucb_scores = {}
        
        for i, candidate in enumerate(self.candidates):
            if len(self.scores[i]) == 0:
                ucb_scores[i] = float('inf')  # 未測試的優先
            else:
                avg_score = np.mean(self.scores[i])
                n_tests = len(self.scores[i])
                exploration = self.c * np.sqrt(np.log(total_tests + 1) / n_tests)
                ucb_scores[i] = avg_score + exploration
        
        return ucb_scores
    
    def select_next_candidate(self):
        """選擇下一個要測試的候選"""
        ucb_scores = self.get_ucb_scores()
        return max(ucb_scores, key=ucb_scores.get)
    
    def update(self, candidate_idx, score):
        """更新候選分數"""
        self.scores[candidate_idx].append(score)
    
    def get_best_candidates(self, k):
        """選出最好的 k 個候選"""
        avg_scores = {
            i: np.mean(scores) if scores else 0
            for i, scores in self.scores.items()
        }
        sorted_candidates = sorted(avg_scores.items(), key=lambda x: x[1], reverse=True)
        return [self.candidates[i] for i, _ in sorted_candidates[:k]]


def bandit_select_prompts(candidates, dataset, beam_width, test_budget=200):
    """
    使用 UCB Bandit 選擇最佳候選
    """
    print(f"   [BANDIT] Selecting {beam_width} from {len(candidates)} candidates...")
    print(f"   [BANDIT] Test budget: {test_budget} evaluations")
    
    bandit = UCBBandit(candidates)
    
    # 智慧分配測試預算
    for _ in range(test_budget):
        idx = bandit.select_next_candidate()
        prompt = candidates[idx]
        
        # 隨機取1筆測試
        sample = random.choice(dataset)
        pred = predict_single(prompt, sample)
        gold = sample['人工修正後情感標籤']
        
        score = 1.0 if pred['Label'] == gold else 0.0
        bandit.update(idx, score)
    
    # 選出最好的
    best_prompts = bandit.get_best_candidates(beam_width)
    
    # 報告統計
    for i, prompt in enumerate(best_prompts[:3]):
        avg_score = np.mean(bandit.scores[candidates.index(prompt)])
        print(f"   [BANDIT] Rank {i+1}: Avg Score = {avg_score:.3f}")
    
    return best_prompts


# --- Main ProTeGi Loop ---

def protegi_optimize(initial_prompt, train_dataset, test_dataset):
    """
    ProTeGi 主優化循環
    """
    print("\n" + "="*60)
    print("ProTeGi Prompt Optimization Starting")
    print("="*60 + "\n")
    
    # 初始化 Beam
    beam = [initial_prompt]
    history = []
    
    # 評估初始提示詞
    print(f"\n{'='*20} ROUND 0 (Baseline) {'='*20}")
    logger.log_stage("round_start", 0, -1, "running", {"phase": "baseline"})
    
    # 記錄初始提示詞
    logger.log_prompt(
        prompt_type="initial",
        round_num=0,
        beam_idx=0,
        prompt_content=initial_prompt,
        metadata={"phase": "baseline"}
    )
    
    acc0, _ = evaluate_prompt(initial_prompt, train_dataset, sample_size=MINIBATCH_SIZE)
    print(f"[BASELINE] Accuracy: {acc0*100:.2f}%")
    
    logger.log_stage("evaluation", 0, -1, "success", {
        "accuracy": acc0,
        "phase": "baseline"
    })
    
    history.append({
        "round": 0,
        "accuracy": acc0,
        "beam_size": 1
    })
    
    logger.log_stage("round_end", 0, -1, "success", {
        "accuracy": acc0,
        "beam_size": 1
    })
    
    # 迭代優化
    for iteration in range(1, NUM_ROUNDS + 1):
        print(f"\n{'='*20} ROUND {iteration} {'='*20}")
        logger.log_stage("round_start", iteration, -1, "running", {
            "beam_size": len(beam)
        })
        
        all_candidates = []
        
        # 對 Beam 中的每個提示詞
        for beam_idx, current_prompt in enumerate(beam):
            print(f"\n   [BEAM {beam_idx+1}/{len(beam)}] Processing...")
            logger.log_stage("beam_processing", iteration, beam_idx, "running", {})
            
            # 1. 評估
            try:
                acc, errors = evaluate_prompt(current_prompt, train_dataset, sample_size=MINIBATCH_SIZE)
                print(f"   [EVAL] Accuracy: {acc*100:.2f}%, Errors: {len(errors)}")
                logger.log_stage("evaluation", iteration, beam_idx, "success", {
                    "accuracy": acc,
                    "num_errors": len(errors)
                })
            except Exception as e:
                print(f"   [ERROR] Evaluation failed: {e}")
                logger.log_stage("evaluation", iteration, beam_idx, "failure", {
                    "error": str(e)
                })
                continue
            
            if len(errors) == 0:
                print(f"   [INFO] Perfect accuracy! Keeping current prompt.")
                all_candidates.append(current_prompt)
                continue
            
            # 2. 生成文字梯度
            try:
                gradients = generate_textual_gradients(current_prompt, errors, num_gradients=NUM_GRADIENTS)
                
                if not gradients:
                    print(f"   [WARN] No gradients generated, keeping current prompt")
                    logger.log_stage("gradient_generation", iteration, beam_idx, "failure", {
                        "reason": "no_gradients",
                        "num_errors": len(errors)
                    })
                    all_candidates.append(current_prompt)
                    continue
                else:
                    logger.log_stage("gradient_generation", iteration, beam_idx, "success", {
                        "num_gradients": len(gradients),
                        "num_errors": len(errors)
                    })
            except Exception as e:
                print(f"   [ERROR] Gradient generation failed: {e}")
                logger.log_stage("gradient_generation", iteration, beam_idx, "failure", {
                    "error": str(e)
                })
                all_candidates.append(current_prompt)
                continue
            
            # 3. 根據梯度編輯提示詞
            for grad_idx, gradient in enumerate(gradients):
                print(f"   [EDIT {grad_idx+1}/{len(gradients)}] Applying gradient...")
                try:
                    new_prompt = edit_prompt_with_gradient(current_prompt, errors, gradient)
                    all_candidates.append(new_prompt)
                    logger.log_stage("prompt_editing", iteration, beam_idx, "success", {
                        "gradient_idx": grad_idx,
                        "total_gradients": len(gradients)
                    })
                    
                    # 4. Monte Carlo 擴展
                    try:
                        variants = generate_mc_variants(new_prompt, num_variants=MC_VARIANTS)
                        all_candidates.extend(variants)
                        logger.log_stage("mc_variant", iteration, beam_idx, "success", {
                            "gradient_idx": grad_idx,
                            "num_variants": len(variants)
                        })
                    except Exception as e:
                        print(f"   [ERROR] MC variant generation failed: {e}")
                        logger.log_stage("mc_variant", iteration, beam_idx, "failure", {
                            "gradient_idx": grad_idx,
                            "error": str(e)
                        })
                except Exception as e:
                    print(f"   [ERROR] Prompt editing failed: {e}")
                    logger.log_stage("prompt_editing", iteration, beam_idx, "failure", {
                        "gradient_idx": grad_idx,
                        "error": str(e)
                    })
        
        # 5. Bandit 選擇
        if len(all_candidates) == 0:
            print("[WARN] No candidates generated, stopping")
            logger.log_stage("bandit_selection", iteration, -1, "failure", {
                "reason": "no_candidates"
            })
            break
        
        print(f"\n   [SELECT] Total candidates: {len(all_candidates)}")
        try:
            beam = bandit_select_prompts(all_candidates, train_dataset, BEAM_WIDTH)
            logger.log_stage("bandit_selection", iteration, -1, "success", {
                "num_candidates": len(all_candidates),
                "selected_beam_width": len(beam)
            })
        except Exception as e:
            print(f"   [ERROR] Bandit selection failed: {e}")
            logger.log_stage("bandit_selection", iteration, -1, "failure", {
                "error": str(e)
            })
            break
        
        # 評估當前最佳
        try:
            best_acc, _ = evaluate_prompt(beam[0], train_dataset, sample_size=MINIBATCH_SIZE)
            print(f"\n   [BEST] Round {iteration} Best Accuracy: {best_acc*100:.2f}%")
            
            # 在測試集上驗證（方案 B 新增）
            test_acc, _ = evaluate_prompt(beam[0], test_dataset, sample_size=50)
            print(f"   [TEST] Test Accuracy: {test_acc*100:.2f}%")
            
            # 過擬合檢測
            overfitting_gap = best_acc - test_acc
            if overfitting_gap > 0.15:
                print(f"   [WARN] Overfitting detected! Train-Test Gap: {overfitting_gap*100:.1f}%")
            
            logger.log_stage("best_evaluation", iteration, -1, "success", {
                "train_accuracy": best_acc,
                "test_accuracy": test_acc,
                "overfitting_gap": overfitting_gap
            })
        except Exception as e:
            print(f"   [ERROR] Best evaluation failed: {e}")
            logger.log_stage("best_evaluation", iteration, -1, "failure", {
                "error": str(e)
            })
            best_acc = 0.0
            test_acc = 0.0
        
        history.append({
            "round": iteration,
            "train_accuracy": best_acc,
            "test_accuracy": test_acc,
            "beam_size": len(beam)
        })
        
        logger.log_stage("round_end", iteration, -1, "success", {
            "accuracy": best_acc,
            "beam_size": len(beam),
            "num_candidates_generated": len(all_candidates)
        })
        
        # 儲存當前最佳
        save_path = os.path.join(DATA_DIR, f"protegi_round_{iteration}_acc_{best_acc:.4f}.txt")
        with open(save_path, 'w', encoding='utf-8') as f:
            f.write(beam[0])
        print(f"   [SAVE] Saved to {save_path}")
        
        # 記錄最佳提示詞
        logger.log_prompt(
            prompt_type="best_of_round",
            round_num=iteration,
            beam_idx=0,
            prompt_content=beam[0],
            metadata={"accuracy": best_acc}
        )
    
    # 最終評估
    print(f"\n{'='*60}")
    print("ProTeGi Optimization Complete")
    print("="*60 + "\n")
    
    # 輸出日誌統計
    print("[LOG] Saving final logs...")
    logger.save_all()  # 保存所有資料到分離的文件
    stats = logger.get_stats()
    print(f"[LOG] Total LLM calls: {stats['total_llm_calls']}")
    print(f"[LOG] Total stages recorded: {stats['total_stages']}")
    print(f"[LOG] Total prompts generated: {stats['total_prompts_generated']}")
    print(f"[LOG] Stage breakdown: {stats['stage_breakdown']}")
    print(f"[LOG] Data saved to: {logger.base_dir}\n")
    
    print("[FINAL] Evaluating on test set...")
    final_prompt = beam[0]
    test_acc, _ = evaluate_prompt(final_prompt, test_dataset, sample_size=None)
    print(f"\n[FINAL] Test Accuracy: {test_acc*100:.2f}%")
    
    # 儲存歷史
    history_path = os.path.join(DATA_DIR, "protegi_history.json")
    with open(history_path, 'w', encoding='utf-8') as f:
        json.dump(history, f, ensure_ascii=False, indent=2)
    
    return final_prompt, history


# --- Main ---

def main():
    # 載入資料
    train_dataset = load_data()
    test_dataset = load_test_data()  # 使用真正的測試集
    
    # 初始提示詞（使用 Round 3 最佳提示詞）
    initial_prompt = build_initial_prompt()
    
    # 執行 ProTeGi 優化
    final_prompt, history = protegi_optimize(initial_prompt, train_dataset, test_dataset)
    
    print("\n[DONE] Optimization completed!")
    print(f"[DONE] Final prompt saved to data/protegi_round_*.txt")


if __name__ == "__main__":
    main()
