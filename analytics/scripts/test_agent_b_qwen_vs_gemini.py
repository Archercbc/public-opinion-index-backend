#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
測試腳本：測試 Qwen 在 Agent B 新邏輯診斷模式上的表現

目的：驗證 Qwen 作為「邏輯診斷師」的能力（知識類 + 邏輯類任務）
"""

import sys
import json
import re
import time
import requests
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from dotenv import load_dotenv
import os

# 添加項目根目錄到路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

load_dotenv(PROJECT_ROOT / ".env")

# 載入環境變數
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
QWEN_MODEL = os.getenv("QWEN_MODEL", "qwen2.5:14b")


class QwenClient:
    """Qwen2.5 14B 本地模型客戶端（透過 Ollama）"""
    
    def __init__(self, ollama_base_url: str = OLLAMA_URL, model_name: str = QWEN_MODEL):
        self.ollama_base_url = ollama_base_url
        self.model_name = model_name
        self._check_ollama_service()
    
    def _check_ollama_service(self):
        """檢查 Ollama 服務是否可用"""
        try:
            response = requests.get(f"{self.ollama_base_url}/api/tags", timeout=5)
            if response.status_code == 200:
                models = response.json().get('models', [])
                model_names = [m.get('name', '') for m in models]
                if self.model_name not in model_names:
                    print(f"⚠️  模型 {self.model_name} 未找到，可用模型：{model_names}")
                    print(f"💡 請執行：ollama pull {self.model_name}")
                else:
                    print(f"✅ 找到模型：{self.model_name}")
            else:
                raise Exception(f"Ollama 服務不可用：HTTP {response.status_code}")
        except Exception as e:
            raise Exception(f"無法連接到 Ollama 服務 ({self.ollama_base_url}): {e}")
    
    def generate(self, prompt: str) -> Tuple[str, float, bool, Optional[str]]:
        """生成回應"""
        start_time = time.time()
        try:
            payload = {
                "model": self.model_name,
                "prompt": prompt,
                "stream": False,
                "format": "json",  # 強制 JSON 輸出
                "options": {
                    "temperature": 0.0,  # 與 Gemini 保持一致
                    "num_predict": 2048,  # 最大輸出長度
                }
            }
            response = requests.post(
                f"{self.ollama_base_url}/api/generate",
                json=payload,
                timeout=300  # 5 分鐘超時
            )
            response.raise_for_status()
            result = response.json()
            duration = time.time() - start_time
            return result.get('response', ''), duration, True, None
        except Exception as e:
            duration = time.time() - start_time
            return "", duration, False, str(e)


def build_agent_b_prompt(batch_summary: List[Dict[str, Any]], target: str, 
                        positive_party: str, negative_party: str) -> str:
    """構建 Agent B 的新邏輯診斷提示詞（與 multi_agent_orchestrator.py 中的相同）"""
    prompt = f"""
# Role: 政治輿情診斷專家 (Agent B)

# Task: 分析 AI 判定錯誤的原因，並產出「搜尋指令」或「邏輯補丁」

# Input:
失敗案例：
{json.dumps(batch_summary, ensure_ascii=False, indent=2)[:4000]}

目標對象：{target}罷免案
- 友方陣營：{positive_party}（被罷免方）
- 敵方陣營：{negative_party}（支持罷免方）

# 診斷邏輯：

## 情境一：Agent A 有提供 Uncertain_Terms（困惑詞彙）

你的工作：**檢查這些詞是否真的是「黑話」**，並生成精確的搜尋指令。

### 🔥 關鍵字黑名單（禁止研究）
**嚴格禁止提取以下通用詞彙**，這些詞彙模型應該已經知道，不需要研究：
- **人名**：{target}、賴清德、柯文哲、侯友宜、黃國昌、王義川等所有政治人物姓名
- **政黨名**：{positive_party}、{negative_party}、民眾黨、時代力量、藍營、綠營、白營
- **通用動詞**：罷免、支持、反對、連署、簽名、投票、選舉
- **通用名詞**：罷免案、選舉、投票、連署書、政治、政黨、立委、議員
- **完整句子**：禁止將整句話（超過 10 個字）當作關鍵字
- **明顯的立場情緒詞**：垃圾、爛黨、無能、廢物、白癡、智障 等純情緒詞彙

### ✅ 只准提取以下類型的詞彙：
- **數字代號**：900、466、817、1450 等數字黑話
- **動植物代號**：青鳥、割草、塔綠班、冥浸洞 等代號
- **特定事件名稱**：捷克案、大姑案、賴皮寮 等具體事件
- **具備知識門檻的代號**：文總、凱達格蘭朝廷 等需要背景知識才能理解的詞彙

### 過濾規則：
1. 如果詞彙在「黑名單」中，**直接跳過**，不要生成 research_task
2. 如果詞彙是明顯的立場情緒詞，**直接跳過**
3. 每則留言最多提取 2 個關鍵詞，優先提取最具知識門檻的詞彙

### 搜尋指令生成原則：
- **新聞類**：關鍵字 + "爭議" + "事件" + "來源"。例如：「900 黑話 意思 爭議」
- **社群類**：關鍵字 + "意思" + "PTT" + "黑話" + "懶人包」。例如：「900 黑話 PTT 意思」
- **不要包含人名或政黨名**：搜尋指令中不要包含「{target}」、「{positive_party}」、「{negative_party}」等通用名詞

## 情境二：Agent A 沒有提供 Uncertain_Terms 但判定錯誤

你的工作：**進行「邏輯斷點分析」**，產出邏輯補丁。

### 邏輯補丁格式：
```
注意：[描述錯誤情境]。正確判斷邏輯應為：[邏輯說明]。
```

### 範例：
- 錯誤情境：模型認為「攻擊范雲 = POSITIVE」（因為范雲是綠營）
- 邏輯補丁：「注意：在罷免案中，深綠支持者也可能攻擊范雲（表現不佳），但這不代表他們支持國民黨。這類『內鬥型』留言應優先看其對罷免案的整體態度。正確判斷邏輯應為：攻擊范雲不代表支持徐巧芯，需進一步判斷發言者對罷免案的整體立場。」

# Output (JSON):
{{
  "diagnosis": "為什麼錯了（簡要說明）",
  "research_tasks": [
    {{
      "term": "詞彙（僅限黑話，已過濾通用詞）",
      "context": "上下文",
      "research_focus": "研究重點",
      "news_queries": ["新聞搜尋關鍵字"],
      "slang_queries": ["社群搜尋關鍵字"]
    }}
  ],
  "logic_patch": "邏輯補丁（如果沒有 Uncertain_Terms 但判錯）"
}}

**重要提示**：
- 如果有 Uncertain_Terms，只輸出 research_tasks，logic_patch 為空字串
- 如果沒有 Uncertain_Terms 但判錯，只輸出 logic_patch，research_tasks 為空陣列
- 搜尋指令要精確但不過於狹窄，確保能找到相關資訊
- news_queries 和 slang_queries 各至少 1 個，最多 3 個

輸出 JSON 格式（僅輸出 JSON，不要其他文字）：
"""
    return prompt


def parse_agent_b_response(response_text: str) -> Dict[str, Any]:
    """解析 Agent B 的新格式回應（包含 diagnosis, research_tasks, logic_patch）"""
    try:
        # 🔥 新格式：包含 diagnosis, research_tasks, logic_patch
        try:
            parsed = json.loads(response_text)
            # 如果包含 diagnosis 欄位，說明是新格式
            if isinstance(parsed, dict) and 'diagnosis' in parsed:
                return {
                    'diagnosis': parsed.get('diagnosis', ''),
                    'research_tasks': parsed.get('research_tasks', []),
                    'logic_patch': parsed.get('logic_patch', '')
                }
        except:
            pass
        
        # 舊格式兼容：只包含 research_tasks
        match = re.search(r'\{[^{}]*"research_tasks"[^{}]*\}', response_text, re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group())
                tasks = parsed.get('research_tasks', [])
                return {
                    'diagnosis': '舊格式（無診斷）',
                    'research_tasks': tasks if isinstance(tasks, list) else [tasks],
                    'logic_patch': ''
                }
            except:
                pass
        
        # 再嘗試解析 JSON 陣列
        match = re.search(r'\[.*\]', response_text, re.DOTALL)
        if match:
            try:
                tasks = json.loads(match.group())
                if isinstance(tasks, dict) and 'research_tasks' in tasks:
                    tasks = tasks['research_tasks']
                return {
                    'diagnosis': '舊格式（無診斷）',
                    'research_tasks': tasks if isinstance(tasks, list) else [tasks],
                    'logic_patch': ''
                }
            except:
                pass
        
        print(f"⚠️  無法解析回應：{response_text[:200]}")
        return {
            'diagnosis': '',
            'research_tasks': [],
            'logic_patch': ''
        }
    except Exception as e:
        print(f"❌ 解析錯誤：{e}")
        return {
            'diagnosis': '',
            'research_tasks': [],
            'logic_patch': ''
        }


def test_agent_b_qwen(test_cases: List[Dict[str, Any]], target: str = "徐巧芯",
                      positive_party: str = "國民黨", negative_party: str = "民進黨"):
    """測試 Agent B 使用 Qwen 的新邏輯診斷模式"""
    
    print("=" * 80)
    print("🧪 Agent B 邏輯診斷測試（Qwen 新邏輯）")
    print("=" * 80)
    
    # 初始化客戶端
    print("\n📡 初始化 Qwen 客戶端...")
    try:
        qwen_client = QwenClient()
        print("✅ Qwen 客戶端初始化成功")
    except Exception as e:
        print(f"❌ Qwen 客戶端初始化失敗：{e}")
        return None
    
    # 分類測試案例（知識類 vs 邏輯類）
    knowledge_cases = []  # 有 Uncertain_Terms
    logic_cases = []      # 沒有 Uncertain_Terms 但判錯
    
    for case in test_cases:
        uncertain_terms = case.get('uncertain_terms', [])
        if uncertain_terms:
            knowledge_cases.append(case)
        else:
            # 檢查是否判錯
            predicted = case.get('predicted_label', '')
            expected = case.get('expected_label', '')
            if predicted != expected:
                logic_cases.append(case)
    
    print(f"\n📊 測試案例分類：")
    print(f"   - 知識類（有 Uncertain_Terms）：{len(knowledge_cases)} 個")
    print(f"   - 邏輯類（沒有 Uncertain_Terms 但判錯）：{len(logic_cases)} 個")
    
    results = {
        "knowledge_tasks": [],
        "logic_tasks": [],
        "test_cases": test_cases,
        "qwen_duration": 0.0,
        "qwen_raw_response": ""
    }
    
    # 測試知識類任務
    if knowledge_cases:
        print("\n" + "=" * 80)
        print("🔬 測試知識類任務（有 Uncertain_Terms）")
        print("=" * 80)
        
        batch_summary = []
        for case in knowledge_cases:
            batch_summary.append({
                "原始留言": case.get('message', ''),
                "困惑詞彙": case.get('uncertain_terms', []),
                "預期標籤": case.get('expected_label', '')
            })
        
        prompt = build_agent_b_prompt(batch_summary, target, positive_party, negative_party)
        
        print("\n🤖 調用 Qwen...")
        response_text, duration, success, error = qwen_client.generate(prompt)
        results['qwen_duration'] += duration
        results['qwen_raw_response'] = response_text
        
        if success:
            print(f"   📝 Qwen 原始回應（前 500 字元）：{response_text[:500]}")
            parsed = parse_agent_b_response(response_text)
            research_tasks = parsed.get('research_tasks', [])
            diagnosis = parsed.get('diagnosis', '')
            
            print(f"✅ Qwen 回應成功（耗時：{duration:.2f} 秒）")
            print(f"   診斷：{diagnosis}")
            print(f"   提取到 {len(research_tasks)} 個研究任務")
            
            if research_tasks:
                for task in research_tasks[:5]:
                    term = task.get('term', 'N/A')
                    focus = task.get('research_focus', 'N/A')[:50]
                    print(f"   - {term}: {focus}...")
            else:
                print(f"   ⚠️  未能解析出研究任務")
            
            results['knowledge_tasks'] = research_tasks
        else:
            print(f"❌ Qwen 回應失敗：{error}")
    
    # 測試邏輯類任務
    if logic_cases:
        print("\n" + "=" * 80)
        print("📝 測試邏輯類任務（沒有 Uncertain_Terms 但判錯）")
        print("=" * 80)
        
        batch_summary = []
        for case in logic_cases:
            batch_summary.append({
                "原始留言": case.get('message', ''),
                "預期標籤": case.get('expected_label', ''),
                "預測標籤": case.get('predicted_label', ''),
                "信心度": case.get('confidence', 0),
                "思考過程": case.get('thought', '')
            })
        
        prompt = build_agent_b_prompt(batch_summary, target, positive_party, negative_party)
        
        print("\n🤖 調用 Qwen...")
        response_text, duration, success, error = qwen_client.generate(prompt)
        results['qwen_duration'] += duration
        results['qwen_raw_response'] += "\n\n--- Logic Tasks ---\n" + response_text
        
        if success:
            print(f"   📝 Qwen 原始回應（前 500 字元）：{response_text[:500]}")
            parsed = parse_agent_b_response(response_text)
            logic_patch = parsed.get('logic_patch', '')
            diagnosis = parsed.get('diagnosis', '')
            
            print(f"✅ Qwen 回應成功（耗時：{duration:.2f} 秒）")
            print(f"   診斷：{diagnosis}")
            
            if logic_patch:
                print(f"   邏輯補丁：{logic_patch[:200]}...")
            else:
                print(f"   ⚠️  未能解析出邏輯補丁")
            
            results['logic_tasks'] = [{
                'diagnosis': diagnosis,
                'logic_patch': logic_patch
            }]
        else:
            print(f"❌ Qwen 回應失敗：{error}")
    
    # 輸出結果
    print("\n" + "=" * 80)
    print("📊 測試結果總結")
    print("=" * 80)
    print(f"   知識類任務：{len(results['knowledge_tasks'])} 個")
    print(f"   邏輯類任務：{len(results['logic_tasks'])} 個")
    print(f"   總耗時：{results['qwen_duration']:.2f} 秒")
    
    # 保存結果
    print("\n" + "=" * 80)
    print("💾 完整結果已保存")
    print("=" * 80)
    
    output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "agent_b_comparison"
    output_dir.mkdir(parents=True, exist_ok=True)
    
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    output_file = output_dir / f"qwen_diagnosis_test_{timestamp}.json"
    
    result = {
        "test_cases": test_cases,
        "knowledge_cases": knowledge_cases,
        "logic_cases": logic_cases,
        "knowledge_tasks": results['knowledge_tasks'],
        "logic_tasks": results['logic_tasks'],
        "qwen_duration": results['qwen_duration'],
        "qwen_raw_response": results['qwen_raw_response'][:2000],
        "timestamp": timestamp
    }
    
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    
    print(f"   結果文件：{output_file}")
    
    return result


def load_test_cases_from_csv(csv_path: str) -> List[Dict[str, Any]]:
    """從 CSV 文件載入測試案例（失敗案例，包含知識類和邏輯類）"""
    comparison = {
        "gemini_count": len(gemini_tasks),
        "qwen_count": len(qwen_tasks),
        "common_terms": [],
        "gemini_only": [],
        "qwen_only": [],
        "quality_score": 0.0
    }
    
    gemini_terms = {task.get('term', '') for task in gemini_tasks if task.get('term')}
    qwen_terms = {task.get('term', '') for task in qwen_tasks if task.get('term')}
    
    comparison["common_terms"] = list(gemini_terms & qwen_terms)
    comparison["gemini_only"] = list(gemini_terms - qwen_terms)
    comparison["qwen_only"] = list(qwen_terms - gemini_terms)
    
    # 計算品質分數（共同詞彙比例）
    if gemini_terms:
        comparison["quality_score"] = len(comparison["common_terms"]) / len(gemini_terms)
    
    return comparison


def test_agent_b_models(test_cases: List[Dict[str, Any]], target: str = "徐巧芯",
                       positive_party: str = "國民黨", negative_party: str = "民進黨"):
    """測試 Agent B 使用不同模型的表現"""
    
    print("=" * 80)
    print("🧪 Agent B 模型比較測試：Qwen vs Gemini")
    print("=" * 80)
    
    # 初始化客戶端
    print("\n📡 初始化模型客戶端...")
    gemini_client = None
    if GEMINI_API_KEY:
        try:
            gemini_client = GeminiClient(GEMINI_API_KEY)
            print("✅ Gemini 客戶端初始化成功")
        except Exception as e:
            print(f"❌ Gemini 客戶端初始化失敗：{e}")
    else:
        print("⚠️  未提供 GEMINI_API_KEY，跳過 Gemini 測試")
    
    try:
        qwen_client = QwenClient()
        print("✅ Qwen 客戶端初始化成功")
    except Exception as e:
        print(f"❌ Qwen 客戶端初始化失敗：{e}")
        return
    
    # 構建提示詞
    batch_summary = []
    for case in test_cases:
        batch_summary.append({
            "原始留言": case.get('message', ''),
            "困惑詞彙": case.get('uncertain_terms', []),
            "預期標籤": case.get('expected_label', '')
        })
    
    prompt = build_agent_b_prompt(batch_summary, target, positive_party, negative_party)
    
    # 測試 Gemini
    gemini_tasks = []
    gemini_duration = 0.0
    gemini_raw_response = ""
    if gemini_client:
        print("\n🤖 測試 Gemini...")
        response_text, duration, success, error = gemini_client.generate(prompt)
        gemini_duration = duration
        gemini_raw_response = response_text
        if success:
            print(f"   📝 Gemini 原始回應（前 500 字元）：{response_text[:500]}")
            gemini_tasks = parse_research_tasks(response_text)
            print(f"✅ Gemini 回應成功（耗時：{duration:.2f} 秒）")
            print(f"   提取到 {len(gemini_tasks)} 個研究任務")
            if gemini_tasks:
                for task in gemini_tasks[:3]:
                    print(f"   - {task.get('term', 'N/A')}: {task.get('research_focus', 'N/A')[:50]}...")
            else:
                print(f"   ⚠️  未能解析出研究任務，請檢查 JSON 格式")
        else:
            print(f"❌ Gemini 回應失敗：{error}")
    
    # 測試 Qwen
    qwen_tasks = []
    qwen_duration = 0.0
    qwen_raw_response = ""
    print("\n🤖 測試 Qwen...")
    response_text, duration, success, error = qwen_client.generate(prompt)
    qwen_duration = duration
    qwen_raw_response = response_text
    if success:
        print(f"   📝 Qwen 原始回應（前 500 字元）：{response_text[:500]}")
        qwen_tasks = parse_research_tasks(response_text)
        print(f"✅ Qwen 回應成功（耗時：{duration:.2f} 秒）")
        print(f"   提取到 {len(qwen_tasks)} 個研究任務")
        if qwen_tasks:
            for task in qwen_tasks[:3]:
                print(f"   - {task.get('term', 'N/A')}: {task.get('research_focus', 'N/A')[:50]}...")
        else:
            print(f"   ⚠️  未能解析出研究任務，請檢查 JSON 格式")
    else:
        print(f"❌ Qwen 回應失敗：{error}")
        return
    
    # 比較結果
    print("\n" + "=" * 80)
    print("📊 比較結果")
    print("=" * 80)
    
    if gemini_client and gemini_tasks:
        comparison = compare_outputs(gemini_tasks, qwen_tasks)
        
        print(f"\n📈 統計資訊：")
        print(f"   Gemini 提取詞彙數：{comparison['gemini_count']}")
        print(f"   Qwen 提取詞彙數：{comparison['qwen_count']}")
        print(f"   共同詞彙數：{len(comparison['common_terms'])}")
        print(f"   品質分數（共同詞彙比例）：{comparison['quality_score']:.2%}")
        
        print(f"\n🔍 共同詞彙：")
        for term in comparison['common_terms']:
            print(f"   - {term}")
        
        if comparison['gemini_only']:
            print(f"\n🔵 Gemini 獨有詞彙：")
            for term in comparison['gemini_only']:
                print(f"   - {term}")
        
        if comparison['qwen_only']:
            print(f"\n🟢 Qwen 獨有詞彙：")
            for term in comparison['qwen_only']:
                print(f"   - {term}")
        
        print(f"\n⏱️  效能比較：")
        print(f"   Gemini 耗時：{gemini_duration:.2f} 秒")
        print(f"   Qwen 耗時：{qwen_duration:.2f} 秒")
        if gemini_duration > 0:
            speedup = gemini_duration / qwen_duration if qwen_duration > 0 else 0
            print(f"   速度比：{speedup:.2f}x")
        
        # 詳細比較每個任務
        print(f"\n📋 詳細任務比較：")
        print(f"{'詞彙':<20} {'Gemini':<10} {'Qwen':<10} {'狀態':<10}")
        print("-" * 60)
        
        all_terms = set(comparison['common_terms'] + comparison['gemini_only'] + comparison['qwen_only'])
        for term in sorted(all_terms):
            gemini_task = next((t for t in gemini_tasks if t.get('term') == term), None)
            qwen_task = next((t for t in qwen_tasks if t.get('term') == term), None)
            
            gemini_status = "✅" if gemini_task else "❌"
            qwen_status = "✅" if qwen_task else "❌"
            match_status = "✅" if (gemini_task and qwen_task) else "⚠️"
            
            print(f"{term:<20} {gemini_status:<10} {qwen_status:<10} {match_status:<10}")
    else:
        print("\n⚠️  無法比較（Gemini 未提供或失敗）")
        print(f"   Qwen 提取詞彙數：{len(qwen_tasks)}")
        print(f"   Qwen 耗時：{qwen_duration:.2f} 秒")
    
    # 輸出完整結果供進一步分析
    print("\n" + "=" * 80)
    print("💾 完整結果已保存")
    print("=" * 80)
    
    output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "agent_b_comparison"
    output_dir.mkdir(parents=True, exist_ok=True)
    
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    output_file = output_dir / f"comparison_{timestamp}.json"
    
    result = {
        "test_cases": test_cases,
        "gemini_tasks": gemini_tasks,
        "qwen_tasks": qwen_tasks,
        "comparison": compare_outputs(gemini_tasks, qwen_tasks) if gemini_tasks else None,
        "gemini_duration": gemini_duration,
        "qwen_duration": qwen_duration,
        "gemini_raw_response": gemini_raw_response[:1000] if gemini_raw_response else "",
        "qwen_raw_response": qwen_raw_response[:1000] if qwen_raw_response else "",
        "timestamp": timestamp
    }
    
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    
    print(f"   結果文件：{output_file}")
    
    return result


def load_test_cases_from_csv(csv_path: str) -> List[Dict[str, Any]]:
    """從 CSV 文件載入測試案例（失敗案例，包含知識類和邏輯類）"""
    import csv
    test_cases = []
    
    # 處理路徑：如果是相對路徑，轉換為絕對路徑
    csv_file = Path(csv_path)
    if not csv_file.is_absolute():
        # 嘗試相對於項目根目錄
        csv_file = PROJECT_ROOT / csv_path
        # 如果還不存在，嘗試相對於當前腳本目錄
        if not csv_file.exists():
            csv_file = Path(__file__).parent / csv_path
    
    if not csv_file.exists():
        raise FileNotFoundError(f"找不到 CSV 文件：{csv_path}\n嘗試的路徑：{csv_file}")
    
    with open(csv_file, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            # 只選擇失敗案例（predicted_label != expected_label 或 confidence == 0）
            predicted = row.get('predicted_label', '')
            expected = row.get('expected_label', '')
            confidence = float(row.get('confidence', 0))
            
            if predicted != expected or confidence == 0:
                # 解析 Uncertain_Terms
                uncertain_terms_str = row.get('uncertain_terms', '[]')
                try:
                    if uncertain_terms_str and uncertain_terms_str.strip():
                        uncertain_terms = json.loads(uncertain_terms_str) if uncertain_terms_str.startswith('[') else []
                    else:
                        uncertain_terms = []
                except Exception as e:
                    print(f"   ⚠️  解析 uncertain_terms 失敗：{uncertain_terms_str[:50]}... 錯誤：{e}")
                    uncertain_terms = []
                
                # 🔥 保留所有失敗案例（包括沒有 uncertain_terms 的邏輯類案例）
                test_cases.append({
                    'message': row.get('原始留言', row.get('message', '')),
                    'uncertain_terms': uncertain_terms,
                    'expected_label': expected,
                    'predicted_label': predicted,
                    'confidence': confidence,
                    'thought': row.get('Thought', row.get('thought', ''))
                })
    
    return test_cases


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="測試 Agent B 使用 Qwen 的新邏輯診斷模式")
    parser.add_argument("--csv", type=str, help="CSV 文件路徑（包含失敗案例）")
    parser.add_argument("--target", type=str, default="徐巧芯", help="目標對象")
    parser.add_argument("--positive-party", type=str, default="國民黨", help="友方陣營")
    parser.add_argument("--negative-party", type=str, default="民進黨", help="敵方陣營")
    parser.add_argument("--limit", type=int, default=10, help="測試案例數量限制")
    
    args = parser.parse_args()
    
    # 載入測試案例
    if args.csv:
        try:
            test_cases = load_test_cases_from_csv(args.csv)
            print(f"📂 從 {args.csv} 載入 {len(test_cases)} 個失敗案例")
        except FileNotFoundError as e:
            print(f"❌ {e}")
            print(f"\n💡 提示：請使用相對於項目根目錄的路徑，例如：")
            print(f"   backend/analytics/outputs/ai_benchmark/fourth/detailed_results_golden_only_20260124_194013.csv")
            sys.exit(1)
    else:
        # 使用預設測試案例（包含知識類和邏輯類）
        test_cases = [
            # 知識類案例（有 Uncertain_Terms）
            {
                "message": "900 又在搞事，這次真的過分了",
                "uncertain_terms": ["900"],
                "expected_label": "NEGATIVE",
                "predicted_label": "POSITIVE",
                "confidence": 0.5
            },
            {
                "message": "文總這次真的過分了，完全無法接受",
                "uncertain_terms": ["文總"],
                "expected_label": "NEGATIVE",
                "predicted_label": "POSITIVE",
                "confidence": 0.5
            },
            # 邏輯類案例（沒有 Uncertain_Terms 但判錯）
            {
                "message": "范雲os:怎麼沒照稿念?",
                "uncertain_terms": [],
                "expected_label": "NEGATIVE",
                "predicted_label": "POSITIVE",
                "confidence": 0.8,
                "thought": "攻擊范雲（綠營）= 支持國民黨 = POSITIVE"
            }
        ]
        print("📂 使用預設測試案例（包含知識類和邏輯類）")
        print(f"   測試案例詳情：")
        for i, case in enumerate(test_cases, 1):
            print(f"   {i}. 留言：{case['message']}")
            if case.get('uncertain_terms'):
                print(f"      類型：知識類 | 困惑詞彙：{case['uncertain_terms']}")
            else:
                print(f"      類型：邏輯類 | 預期：{case['expected_label']} | 預測：{case['predicted_label']}")
    
    # 限制測試案例數量
    test_cases = test_cases[:args.limit]
    print(f"🧪 測試 {len(test_cases)} 個案例")
    for i, case in enumerate(test_cases, 1):
        print(f"   {i}. 留言：{case.get('message', '')[:50]}...")
        print(f"      困惑詞彙：{case.get('uncertain_terms', [])}")
    print()
    
    # 執行測試
    result = test_agent_b_qwen(
        test_cases,
        target=args.target,
        positive_party=args.positive_party,
        negative_party=args.negative_party
    )
    
    print("\n✅ 測試完成！")
