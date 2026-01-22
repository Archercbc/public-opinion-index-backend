#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gemini vs Qwen2.5 14B 輸出品質比對腳本

功能：
1. 使用相同的測試案例，分別調用 Gemini 和 Qwen2.5 14B
2. 比對輸出品質（JSON 格式正確性、內容完整性、邏輯一致性）
3. 生成詳細的比對報告
"""

import json
import re
import sys
import time
import logging
import requests
import argparse
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime
from dotenv import load_dotenv
import os

# 添加項目根目錄到路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

# 載入環境變數
backend_env_path = Path(__file__).resolve().parent.parent.parent / ".env"
load_dotenv(backend_env_path)


class GeminiClient:
    """Gemini API 客戶端"""
    
    def __init__(self, api_key: Optional[str] = None):
        from google import genai
        if not api_key:
            api_key = os.getenv('GEMINI_API_KEY', '').split(',')[0] if os.getenv('GEMINI_API_KEY') else None
        
        if not api_key:
            raise ValueError("未提供 Gemini API key")
        
        self.client = genai.Client(api_key=api_key)
        self.model_id = "gemini-2.5-flash-lite"
    
    def generate(self, prompt: str) -> Tuple[str, float, bool, Optional[str]]:
        """生成回應"""
        start_time = time.time()
        try:
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=prompt
            )
            duration = time.time() - start_time
            return response.text, duration, True, None
        except Exception as e:
            duration = time.time() - start_time
            return "", duration, False, str(e)


class QwenClient:
    """Qwen2.5 14B 本地模型客戶端（透過 Ollama）"""
    
    def __init__(self, ollama_base_url: str = "http://localhost:11434", model_name: str = "qwen2.5:14b"):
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
                    logger.warning(f"⚠️  模型 {self.model_name} 未找到，可用模型：{model_names}")
                    logger.info(f"💡 請執行：ollama pull {self.model_name}")
                else:
                    logger.info(f"✅ 找到模型：{self.model_name}")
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
                "temperature": 0.0,  # 與 Gemini 保持一致
                "options": {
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


class QualityComparator:
    """輸出品質比對器"""
    
    def __init__(self):
        self.test_cases = self._load_test_cases()
    
    def _load_test_cases(self) -> List[Dict[str, Any]]:
        """載入測試案例"""
        # 使用 Agent C 的實際 prompt 格式
        test_cases = [
            {
                "term": "900",
                "research_content": """
【搜尋：900 黑話 PTT】900 是台灣政治人物徐巧芯的網路代號，源自她在 PTT 上的暱稱。
【搜尋：900 政治 意思】900 在政治語境中代表徐巧芯，常用於 PTT、Threads 等社群平台。
【搜尋：900 台灣政治人物】徐巧芯是國民黨籍立委，因揭弊事件被稱為「900」。
【NewsFact】徐巧芯 900 代號: 徐巧芯因揭弊事件獲得「900」這個網路代號。
                """,
                "research_focus": "900在台灣政治嘲諷中的具體指代對象及其立場極性",
                "person_name": "徐巧芯",
                "positive_party": "國民黨",
                "negative_party": "民進黨"
            },
            {
                "term": "466",
                "research_content": """
【搜尋：466 黑話 PTT】466 是徐巧芯助理費爭議事件的代號。
【搜尋：466 政治 意思】466 代表徐巧芯助理費爭議，金額為 466 元。
【NewsFact】徐巧芯 466 事件: 徐巧芯因助理費爭議被稱為「466」。
                """,
                "research_focus": "466在台灣政治嘲諷中的具體指代對象及其立場極性",
                "person_name": "徐巧芯",
                "positive_party": "國民黨",
                "negative_party": "民進黨"
            },
            {
                "term": "雲豹公主",
                "research_content": """
【搜尋：雲豹公主 意思 PTT】雲豹公主是民進黨立委賴品妤的負面綽號。
【搜尋：雲豹公主 政治人物】賴品妤因家族與雲豹能源的關係被稱為「雲豹公主」。
【NewsFact】賴品妤 雲豹公主: 賴品妤因家族與雲豹能源的關係獲得「雲豹公主」這個負面綽號。
                """,
                "research_focus": "雲豹公主在台灣政治嘲諷中的具體指代對象及其立場極性",
                "person_name": "徐巧芯",
                "positive_party": "國民黨",
                "negative_party": "民進黨"
            }
        ]
        return test_cases
    
    def _build_prompt(self, test_case: Dict[str, Any]) -> str:
        """構建測試 prompt"""
        return f"""
任務：根據以下研究內容，為詞彙「{test_case['term']}」產出 Golden RAG 邏輯條目。
研究重點：{test_case['research_focus']}
上下文：{test_case['person_name']} 屬於 {test_case['positive_party']} 陣營，{test_case['positive_party']} 為友方，{test_case['negative_party']} 為敵方。

研究內容：
{test_case['research_content']}

請回答：
1. 如果這則留言出現「{test_case['term']}」，它對 {test_case['person_name']} 罷免案的立場是支持還是反對？
2. 有沒有什麼情況會導致立場反轉？（例如：受詞不同、語氣不同）

輸出 JSON 格式：
{{
    "keywords": ["{test_case['term']}", "相關關鍵字1", "相關關鍵字2"],
    "label": "POSITIVE | NEGATIVE | NEUTRAL | LOGIC_GATE",
    "logic": "IF {{條件}} THEN Label = {{標籤}}（如果是 LOGIC_GATE）",
    "meaning": "50字內解釋此詞彙在政治語境下的含意",
    "object": "對象類型（友方/敵方/特定人物）",
    "action": "動作類型（攻擊/捍衛/嘲諷）",
    "importance": "high"
}}
"""
    
    def _parse_json_response(self, text: str) -> Tuple[Optional[Dict], bool, str]:
        """解析 JSON 回應"""
        try:
            # 嘗試直接解析
            match = re.search(r'\{.*\}', text, re.DOTALL)
            if match:
                parsed = json.loads(match.group())
                return parsed, True, "成功解析 JSON"
            return None, False, "未找到 JSON 格式"
        except json.JSONDecodeError as e:
            return None, False, f"JSON 解析錯誤：{str(e)}"
    
    def _evaluate_quality(self, response: Dict[str, Any], test_case: Dict[str, Any]) -> Dict[str, Any]:
        """評估輸出品質"""
        scores = {
            'json_valid': False,
            'has_keywords': False,
            'has_label': False,
            'has_meaning': False,
            'has_object': False,
            'has_action': False,
            'label_valid': False,
            'meaning_length_ok': False,
            'keywords_count': 0,
            'quality_score': 0.0
        }
        
        if not response:
            return scores
        
        # JSON 格式正確性
        scores['json_valid'] = isinstance(response, dict)
        
        # 必要欄位檢查（確保返回布林值）
        scores['has_keywords'] = bool('keywords' in response and isinstance(response.get('keywords'), list))
        scores['has_label'] = bool('label' in response)
        scores['has_meaning'] = bool('meaning' in response and response.get('meaning'))
        scores['has_object'] = bool('object' in response)
        scores['has_action'] = bool('action' in response)
        
        # Label 有效性
        valid_labels = ['POSITIVE', 'NEGATIVE', 'NEUTRAL', 'LOGIC_GATE']
        scores['label_valid'] = bool(response.get('label') in valid_labels)
        
        # Meaning 長度檢查（50字內）
        meaning = response.get('meaning', '')
        scores['meaning_length_ok'] = bool(len(str(meaning)) <= 50)
        
        # Keywords 數量
        scores['keywords_count'] = len(response.get('keywords', []))
        
        # 計算品質分數（0-100）- 確保所有值都是布林值
        quality_checks = [
            bool(scores['json_valid']),
            bool(scores['has_keywords']),
            bool(scores['has_label']),
            bool(scores['has_meaning']),
            bool(scores['has_object']),
            bool(scores['has_action']),
            bool(scores['label_valid']),
            bool(scores['meaning_length_ok'])
        ]
        scores['quality_score'] = (sum(quality_checks) / len(quality_checks)) * 100 if quality_checks else 0.0
        
        return scores
    
    def compare(self, gemini_client: GeminiClient, qwen_client: QwenClient) -> Dict[str, Any]:
        """執行比對"""
        results = {
            'test_cases': [],
            'summary': {
                'gemini': {'total': 0, 'success': 0, 'avg_quality': 0.0, 'avg_duration': 0.0},
                'qwen': {'total': 0, 'success': 0, 'avg_quality': 0.0, 'avg_duration': 0.0}
            }
        }
        
        gemini_qualities = []
        qwen_qualities = []
        gemini_durations = []
        qwen_durations = []
        
        for idx, test_case in enumerate(self.test_cases, 1):
            logger.info(f"\n{'='*80}")
            logger.info(f"測試案例 {idx}/{len(self.test_cases)}: {test_case['term']}")
            logger.info(f"{'='*80}")
            
            prompt = self._build_prompt(test_case)
            
            # Gemini 測試
            logger.info("🤖 測試 Gemini...")
            gemini_text, gemini_duration, gemini_success, gemini_error = gemini_client.generate(prompt)
            gemini_durations.append(gemini_duration)
            
            gemini_parsed, gemini_json_valid, gemini_json_error = self._parse_json_response(gemini_text)
            gemini_quality = self._evaluate_quality(gemini_parsed, test_case) if gemini_parsed else {'quality_score': 0.0}
            gemini_qualities.append(gemini_quality['quality_score'])
            
            logger.info(f"   ✅ 成功: {gemini_success}, 耗時: {gemini_duration:.2f}s")
            logger.info(f"   📊 JSON 有效: {gemini_json_valid}, 品質分數: {gemini_quality['quality_score']:.1f}")
            if gemini_error:
                logger.warning(f"   ⚠️  錯誤: {gemini_error}")
            
            # Qwen 測試
            logger.info("🐉 測試 Qwen2.5 14B...")
            qwen_text, qwen_duration, qwen_success, qwen_error = qwen_client.generate(prompt)
            qwen_durations.append(qwen_duration)
            
            qwen_parsed, qwen_json_valid, qwen_json_error = self._parse_json_response(qwen_text)
            qwen_quality = self._evaluate_quality(qwen_parsed, test_case) if qwen_parsed else {'quality_score': 0.0}
            qwen_qualities.append(qwen_quality['quality_score'])
            
            logger.info(f"   ✅ 成功: {qwen_success}, 耗時: {qwen_duration:.2f}s")
            logger.info(f"   📊 JSON 有效: {qwen_json_valid}, 品質分數: {qwen_quality['quality_score']:.1f}")
            if qwen_error:
                logger.warning(f"   ⚠️  錯誤: {qwen_error}")
            
            # 記錄結果
            case_result = {
                'term': test_case['term'],
                'gemini': {
                    'success': gemini_success,
                    'duration': gemini_duration,
                    'json_valid': gemini_json_valid,
                    'quality': gemini_quality,
                    'response': gemini_text[:500] if gemini_text else None,
                    'error': gemini_error
                },
                'qwen': {
                    'success': qwen_success,
                    'duration': qwen_duration,
                    'json_valid': qwen_json_valid,
                    'quality': qwen_quality,
                    'response': qwen_text[:500] if qwen_text else None,
                    'error': qwen_error
                }
            }
            results['test_cases'].append(case_result)
            
            # 更新統計
            if gemini_success and gemini_json_valid:
                results['summary']['gemini']['success'] += 1
            if qwen_success and qwen_json_valid:
                results['summary']['qwen']['success'] += 1
        
        # 計算平均值
        results['summary']['gemini']['total'] = len(self.test_cases)
        results['summary']['qwen']['total'] = len(self.test_cases)
        results['summary']['gemini']['avg_quality'] = sum(gemini_qualities) / len(gemini_qualities) if gemini_qualities else 0.0
        results['summary']['qwen']['avg_quality'] = sum(qwen_qualities) / len(qwen_qualities) if qwen_qualities else 0.0
        results['summary']['gemini']['avg_duration'] = sum(gemini_durations) / len(gemini_durations) if gemini_durations else 0.0
        results['summary']['qwen']['avg_duration'] = sum(qwen_durations) / len(qwen_durations) if qwen_durations else 0.0
        
        return results
    
    def save_report(self, results: Dict[str, Any], output_path: Path):
        """保存比對報告"""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        report = {
            'timestamp': datetime.now().isoformat(),
            'summary': results['summary'],
            'test_cases': results['test_cases']
        }
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        
        logger.info(f"\n{'='*80}")
        logger.info("📊 比對報告摘要")
        logger.info(f"{'='*80}")
        logger.info(f"Gemini:")
        logger.info(f"  成功率: {results['summary']['gemini']['success']}/{results['summary']['gemini']['total']}")
        logger.info(f"  平均品質分數: {results['summary']['gemini']['avg_quality']:.1f}/100")
        logger.info(f"  平均耗時: {results['summary']['gemini']['avg_duration']:.2f}s")
        logger.info(f"\nQwen2.5 14B:")
        logger.info(f"  成功率: {results['summary']['qwen']['success']}/{results['summary']['qwen']['total']}")
        logger.info(f"  平均品質分數: {results['summary']['qwen']['avg_quality']:.1f}/100")
        logger.info(f"  平均耗時: {results['summary']['qwen']['avg_duration']:.2f}s")
        logger.info(f"\n✅ 詳細報告已保存至: {output_path}")


def main():
    parser = argparse.ArgumentParser(description="Gemini vs Qwen2.5 14B 輸出品質比對")
    parser.add_argument("--ollama-url", type=str, default="http://localhost:11434", help="Ollama 服務 URL")
    parser.add_argument("--qwen-model", type=str, default="qwen2.5:14b", help="Qwen 模型名稱")
    parser.add_argument("--output", type=str, default=None, help="輸出報告路徑")
    
    args = parser.parse_args()
    
    # 確定輸出路徑
    if not args.output:
        output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "model_comparison"
        output_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        args.output = output_dir / f"gemini_vs_qwen_{timestamp}.json"
    else:
        args.output = Path(args.output)
    
    try:
        # 初始化客戶端
        logger.info("🔧 初始化 Gemini 客戶端...")
        gemini_client = GeminiClient()
        
        logger.info("🔧 初始化 Qwen2.5 14B 客戶端...")
        qwen_client = QwenClient(args.ollama_url, args.qwen_model)
        
        # 執行比對
        comparator = QualityComparator()
        results = comparator.compare(gemini_client, qwen_client)
        
        # 保存報告
        comparator.save_report(results, args.output)
        
    except Exception as e:
        logger.error(f"❌ 比對失敗: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
