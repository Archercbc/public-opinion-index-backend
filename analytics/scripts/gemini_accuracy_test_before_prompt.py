#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gemini 情感分析準確率測試腳本
使用 Gemini API 分析訓練資料並計算準確率
"""

import os
import csv
import json
import time
import logging
from typing import Dict, List, Any, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed
import google.generativeai as genai
from dotenv import load_dotenv
from datetime import datetime
import pandas as pd
from pathlib import Path

# 獲取腳本所在目錄的上兩層目錄（專案根目錄）
PROJECT_ROOT = Path(__file__).parent.parent.parent

# 如果當前工作目錄是 backend 子目錄，調整路徑
current_dir = Path.cwd()
if current_dir.name == 'backend':
    # 從 backend 目錄運行，PROJECT_ROOT 應該是父目錄
    PROJECT_ROOT = current_dir.parent

# 載入環境變數
load_dotenv(Path(__file__).parent.parent.parent / ".env")

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('gemini_accuracy_test.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class GeminiAccuracyTester:
    """Gemini 準確率測試器"""

    def __init__(self):
        # 載入 Gemini API Key（支援多個 key 用逗號分隔）
        gemini_api_keys_str = os.getenv('GEMINI_API_KEY')
        if not gemini_api_keys_str:
            raise ValueError("請在 .env 檔案中設定 GEMINI_API_KEY")

        # 解析多個 API key
        self.gemini_api_keys = [key.strip() for key in gemini_api_keys_str.split(',') if key.strip()]
        if not self.gemini_api_keys:
            raise ValueError("GEMINI_API_KEY 格式錯誤，請用逗號分隔多個 key")

        # 使用第一個 key 進行初始配置
        genai.configure(api_key=self.gemini_api_keys[0])
        self.model = genai.GenerativeModel('gemini-2.0-flash-exp')

        # 初始化 key 輪換索引
        self._current_gemini_key_index = 0

        # 測試配置
        self.max_workers = 5  # 控制並行數量避免超過 API 限制
        self.batch_size = 100  # 批次處理大小

        # 統計數據
        self.total_processed = 0
        self.correct_predictions = 0
        self.errors = 0
        self.results = []

    def create_analysis_prompt(self, target: str, positive_party: str, negative_party: str,
                             combined_content: str) -> str:
        """創建分析提示詞"""
        return f"""你是一位專業的語意理解與輿情分析員，任務是根據政治留言的語意、情緒與立場，判斷其對於「立法委員{target}罷免案的情緒與立場判斷」，並回傳格式正確的 JSON 結果。
支持罷免{target}是負面(NEGATIVE)
反對罷免{target}是正面(POSITIVE)

【分析任務】
請根據下列使用者的所有留言內容，判斷：
1. 該使用者的每一則留言，判斷整體立場（Label）：
   - 是否支持罷免{target}（{positive_party}立委）NEGATIVE？
   - 或是反對罷免（即支持{target}或批評{negative_party}）POSITIVE？

2. 該使用者留言情緒（Emotion）：從以下八種中選擇最接近的情緒。判斷原則：假如用戶偏向支持罷免則情緒請往負面情緒為優先，反之用戶反對罷免情緒則是正面情緒為優先。
3. 最後說明評判的原因

【立場分類規則】
- NEGATIVE：留言表達支持罷免{target}，或批評{positive_party}、{target}本人，支持{negative_party}或其立場。
- POSITIVE：留言反對罷免{target}，或批評{negative_party}、支持{positive_party}、或{target}本人。
- 若留言內容模糊或無法判斷，請以語氣傾向與上下文意圖推論最可能立場。
- 反對或批評{negative_party}為POSITIVE
- 國民黨是藍營，民進黨是綠營，依據立委所屬政黨判斷是否支持罷免
- 如果政黨為國民黨那批評民進黨、賴清德總統、相關民進黨議員為POSITIVE，反之亦然
- 如果政黨為民進黨那批評國民黨、陳水扁、馬英九、相關民進黨議員為POSITIVE，反之亦然

【強化判讀重點】
- 若出現嘲諷、反話、雙關語、鄉民語氣，需判斷是否為反語，並根據語境還原真實立場。
- 留言若批評對象是"{negative_party}"、"總統"、"綠營"傾向 POSITIVE，批評"{positive_party}"、"{target}"、"藍營"傾向 NEGATIVE。
- 若內容太模糊，可根據語氣合理推測立場，但不強行猜測。
- 強調{positive_party}與共產黨合作的為負面
- 如果有表達對政治人物的反感，則根據反感的陣營，判別是否支持罷免
- 忽略新聞網站來源文字

【情緒分類規則】
請從以下八種英文小寫情緒中選擇最符合者：
- anger: 氣、火大、無恥、去死、惱怒、抓狂、氣死人
- disgust: 噁、垃圾、爛、快吐、髒、惡心、臭
- fear: 怕、恐、好可怕、擔憂、不安、害怕
- surprise: 竟然、傻眼、沒想到、驚呆、嚇到、不可思議
- joy: 太好了、爽翻、開心、歡呼、開心到不行
- trust: 支持、相信、挺你、信任、為你加油
- anticipation: 期待、快點、拭目以待、等著瞧、有感覺
- sadness: 可憐、難過、失望、痛心、心碎、悲傷

請務必以以下 JSON Schema 格式回傳，不要包含任何其他文字：
{{
  "Label": "POSITIVE" | "NEGATIVE",
  "Emotion": "joy" | "trust" | "anticipation" | "sadness" | "surprise" | "disgust" | "fear" | "anger"
  "Reasoning": "判斷理由20字內"
}}

整合留言內容：{combined_content}
"""

    def load_training_data(self, csv_path: str) -> List[Dict[str, Any]]:
        """載入訓練資料"""
        logger.info(f"載入訓練資料: {csv_path}")

        training_data = []
        try:
            df = pd.read_csv(csv_path, encoding='utf-8-sig')

            # 檢查必要的欄位
            required_columns = ['留言內容', '人工修正後情感標籤']
            for col in required_columns:
                if col not in df.columns:
                    raise ValueError(f"CSV 檔案缺少必要欄位: {col}")

            for idx, row in df.iterrows():
                content = str(row['留言內容']).strip()
                true_label = str(row['人工修正後情感標籤']).strip()

                if content and true_label in ['POSITIVE', 'NEGATIVE']:
                    training_data.append({
                        'index': idx,
                        'content': content,
                        'true_label': true_label,
                        'predicted_label': None,
                        'predicted_emotion': None,
                        'reasoning': None,
                        'confidence': None,
                        'error': None
                    })

            logger.info(f"成功載入 {len(training_data)} 條有效訓練資料")
            return training_data

        except Exception as e:
            logger.error(f"載入訓練資料失敗: {e}")
            raise

    def analyze_single_message(self, message_data: Dict[str, Any]) -> Dict[str, Any]:
        """分析單條訊息（支援多個 API key 輪流使用）"""
        max_retries = len(self.gemini_api_keys)
        last_error = None

        for attempt in range(max_retries):
            try:
                content = message_data['content']

                # 選擇當前 key
                current_key_index = (self._current_gemini_key_index + attempt) % len(self.gemini_api_keys)
                api_key = self.gemini_api_keys[current_key_index]

                # 重新配置 Gemini API（如果 key 不同）
                genai.configure(api_key=api_key)

                # 創建分析提示詞 (使用徐巧芯作為目標)
                prompt = self.create_analysis_prompt(
                    target="徐巧芯",
                    positive_party="國民黨",
                    negative_party="民進黨",
                    combined_content=content
                )

                # 呼叫 Gemini API
                response = self.model.generate_content(
                    prompt,
                    generation_config=genai.types.GenerationConfig(
                        temperature=0.1,  # 降低溫度以提高一致性
                        top_p=0.9,
                        max_output_tokens=2000  # 增加 token 限制避免回應被截斷
                    )
                )

                # 解析回應
                response_text = response.text.strip()

                # 嘗試解析 JSON
                try:
                    # 移除可能的 markdown 標記
                    if response_text.startswith('```json'):
                        response_text = response_text[7:]
                    if response_text.endswith('```'):
                        response_text = response_text[:-3]

                    # 清理回應文本
                    cleaned_text = response_text.strip()

                    # 嘗試修復可能的截斷 JSON
                    if not cleaned_text.endswith('}'):
                        # 如果 JSON 不完整，嘗試在最後一個完整字段後關閉
                        last_complete_field = cleaned_text.rfind('",')
                        if last_complete_field > 0:
                            cleaned_text = cleaned_text[:last_complete_field + 2] + '\n}'

                    # 嘗試直接解析 JSON
                    result = json.loads(cleaned_text)

                    predicted_label = result.get('Label', '').upper()
                    predicted_emotion = result.get('Emotion', '').lower()
                    reasoning = result.get('Reasoning', '')

                    # 驗證預測結果
                    if predicted_label not in ['POSITIVE', 'NEGATIVE']:
                        raise ValueError(f"無效的預測標籤: {predicted_label}")

                    valid_emotions = ['joy', 'trust', 'anticipation', 'sadness',
                                    'surprise', 'disgust', 'fear', 'anger']
                    if predicted_emotion not in valid_emotions:
                        predicted_emotion = 'neutral'  # 預設值

                    # 成功調用，記錄使用的 key 索引供下次使用
                    self._current_gemini_key_index = (current_key_index + 1) % len(self.gemini_api_keys)
                    logger.debug(f"✅ Gemini API 調用成功（使用 Key #{current_key_index + 1}）")

                    return {
                        'predicted_label': predicted_label,
                        'predicted_emotion': predicted_emotion,
                        'reasoning': reasoning,
                        'confidence': 1.0,  # Gemini 不提供信心分數
                        'raw_response': response_text,  # 保存原始回復
                        'error': None
                    }

                except json.JSONDecodeError as e:
                    logger.warning(f"JSON 解析失敗，嘗試修復的回應: {cleaned_text if 'cleaned_text' in locals() else response_text}")

                    # 即使解析失敗，也嘗試從原始回應中提取基本信息
                    try:
                        # 簡單的正則表達式提取
                        import re
                        label_match = re.search(r'"Label"\s*:\s*"([^"]*)"', response_text, re.IGNORECASE)
                        emotion_match = re.search(r'"Emotion"\s*:\s*"([^"]*)"', response_text, re.IGNORECASE)

                        predicted_label = label_match.group(1).upper() if label_match else None
                        predicted_emotion = emotion_match.group(1).lower() if emotion_match else None

                        if predicted_label in ['POSITIVE', 'NEGATIVE']:
                            logger.info(f"⚠️ 通過正則表達式提取成功: Label={predicted_label}, Emotion={predicted_emotion}")
                            # 成功調用，記錄使用的 key 索引供下次使用
                            self._current_gemini_key_index = (current_key_index + 1) % len(self.gemini_api_keys)
                            return {
                                'predicted_label': predicted_label,
                                'predicted_emotion': predicted_emotion,
                                'reasoning': 'JSON解析失敗，只能提取基本信息',
                                'confidence': 0.5,  # 降低信心分數
                                'raw_response': response_text,
                                'error': f"JSON 解析失敗但通過正則提取: {e}"
                            }
                    except Exception as regex_error:
                        logger.warning(f"正則表達式提取也失敗: {regex_error}")

                    return {
                        'predicted_label': None,
                        'predicted_emotion': None,
                        'reasoning': None,
                        'confidence': None,
                        'raw_response': response_text,  # 保存原始回復用於後續分析
                        'error': f"JSON 解析失敗: {e}, 回應長度: {len(response_text)}"
                    }

            except Exception as e:
                last_error = str(e)
                logger.warning(f"⚠️ Gemini API Key #{current_key_index + 1} 調用失敗: {e}")

                # 如果是速率限制或配額問題，嘗試下一個 key
                if "quota" in last_error.lower() or "rate" in last_error.lower() or "429" in last_error:
                    logger.info(f"🔄 切換到下一個 API Key（當前: #{current_key_index + 1}）")
                    continue
                else:
                    # 如果是其他錯誤，直接返回錯誤
                    return {
                        'predicted_label': None,
                        'predicted_emotion': None,
                        'reasoning': None,
                        'confidence': None,
                        'raw_response': None,  # API 呼叫失敗，沒有回復
                        'error': f"API 呼叫失敗: {last_error}"
                    }

        # 所有 key 都失敗了
        error_msg = f"所有 {len(self.gemini_api_keys)} 個 Gemini API key 均調用失敗，最後錯誤: {last_error}"
        logger.error(f"❌ {error_msg}")
        return {
            'predicted_label': None,
            'predicted_emotion': None,
            'reasoning': None,
            'confidence': None,
            'raw_response': None,
            'error': error_msg
        }

    def analyze_batch(self, batch_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """批次分析訊息（並行處理）"""
        results = []

        # 使用 ThreadPoolExecutor 進行並行處理
        max_workers = min(len(batch_data), 5)  # 最多 5 個並行請求，避免過度負載

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # 提交所有任務
            future_to_data = {executor.submit(self.analyze_single_message, message_data): message_data
                            for message_data in batch_data}

            # 收集結果
            for future in as_completed(future_to_data):
                message_data = future_to_data[future]
                try:
                    result = future.result()
                    message_data.update(result)

                    # 更新統計
                    self.total_processed += 1
                    if result['predicted_label'] == message_data['true_label']:
                        self.correct_predictions += 1
                    if result['error']:
                        self.errors += 1

                    results.append(message_data)

                except Exception as e:
                    logger.error(f"批次處理中的任務失敗: {e}")
                    # 即使失敗也要添加到結果中
                    message_data.update({
                        'predicted_label': None,
                        'predicted_emotion': None,
                        'reasoning': None,
                        'confidence': None,
                        'error': f"批次處理失敗: {str(e)}"
                    })
                    results.append(message_data)
                    self.total_processed += 1
                    self.errors += 1

        return results

    def calculate_metrics(self, results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """計算評估指標"""
        total = len(results)
        correct = sum(1 for r in results if r['predicted_label'] == r['true_label'])
        errors = sum(1 for r in results if r['error'])

        # 分類指標
        true_positives = sum(1 for r in results if r['true_label'] == 'POSITIVE' and r['predicted_label'] == 'POSITIVE')
        false_positives = sum(1 for r in results if r['true_label'] == 'NEGATIVE' and r['predicted_label'] == 'POSITIVE')
        true_negatives = sum(1 for r in results if r['true_label'] == 'NEGATIVE' and r['predicted_label'] == 'NEGATIVE')
        false_negatives = sum(1 for r in results if r['true_label'] == 'POSITIVE' and r['predicted_label'] == 'NEGATIVE')

        # 避免除零錯誤
        precision_pos = true_positives / (true_positives + false_positives) if (true_positives + false_positives) > 0 else 0
        recall_pos = true_positives / (true_positives + false_negatives) if (true_positives + false_negatives) > 0 else 0
        precision_neg = true_negatives / (true_negatives + false_negatives) if (true_negatives + false_negatives) > 0 else 0
        recall_neg = true_negatives / (true_negatives + false_positives) if (true_negatives + false_positives) > 0 else 0

        f1_pos = 2 * precision_pos * recall_pos / (precision_pos + recall_pos) if (precision_pos + recall_pos) > 0 else 0
        f1_neg = 2 * precision_neg * recall_neg / (precision_neg + recall_neg) if (precision_neg + recall_neg) > 0 else 0

        return {
            '總樣本數': total,
            '正確預測': correct,
            '錯誤數': errors,
            '準確率': correct / total if total > 0 else 0,
            'POSITIVE': {
                'precision': precision_pos,
                'recall': recall_pos,
                'f1_score': f1_pos,
                '樣本數': sum(1 for r in results if r['true_label'] == 'POSITIVE')
            },
            'NEGATIVE': {
                'precision': precision_neg,
                'recall': recall_neg,
                'f1_score': f1_neg,
                '樣本數': sum(1 for r in results if r['true_label'] == 'NEGATIVE')
            },
            '巨集平均F1': (f1_pos + f1_neg) / 2
        }

    def save_results(self, results: List[Dict[str, Any]], metrics: Dict[str, Any],
                    output_dir: str = "analytics/outputs/gemini_accuracy_test"):
        """儲存測試結果 - 只輸出兩份文件"""
        os.makedirs(output_dir, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # 1. 正確率報告 (包含詳細指標和統計)
        report_path = os.path.join(output_dir, f"accuracy_report_{timestamp}.txt")
        with open(report_path, 'w', encoding='utf-8') as f:
            f.write("=" * 80 + "\n")
            f.write("🎯 Gemini 情感分析準確率測試報告\n")
            f.write("=" * 80 + "\n\n")

            f.write("📊 整體統計:\n")
            f.write(f"   總樣本數: {metrics['總樣本數']}\n")
            f.write(f"   正確率: {metrics['準確率']:.1%}\n")
            f.write(f"   處理錯誤: {metrics['錯誤數']} 條\n\n")

            f.write("📈 分類指標:\n")
            f.write("POSITIVE 類別:\n")
            f.write(f"   Precision: {metrics['POSITIVE']['precision']:.3f}\n")
            f.write(f"   Recall: {metrics['POSITIVE']['recall']:.3f}\n")
            f.write(f"   F1 Score: {metrics['POSITIVE']['f1_score']:.3f}\n")
            f.write(f"   樣本數: {metrics['POSITIVE']['樣本數']}\n\n")

            f.write("NEGATIVE 類別:\n")
            f.write(f"   Precision: {metrics['NEGATIVE']['precision']:.3f}\n")
            f.write(f"   Recall: {metrics['NEGATIVE']['recall']:.3f}\n")
            f.write(f"   F1 Score: {metrics['NEGATIVE']['f1_score']:.3f}\n")
            f.write(f"   樣本數: {metrics['NEGATIVE']['樣本數']}\n\n")

            f.write("📊 綜合指標:\n")
            f.write(".3f")

            f.write("\n" + "=" * 80 + "\n")
            f.write("詳細錯誤統計:\n")
            error_counts = {}
            for result in results:
                if result['error']:
                    error_type = result['error'].split(':')[0] if ':' in result['error'] else result['error']
                    error_counts[error_type] = error_counts.get(error_type, 0) + 1

            for error_type, count in error_counts.items():
                f.write(f"   {error_type}: {count} 條\n")

            if not error_counts:
                f.write("   無錯誤記錄\n")

            f.write("=" * 80 + "\n")

        # 2. 判斷後的 CSV (包含所有預測結果)
        csv_path = os.path.join(output_dir, f"predictions_{timestamp}.csv")
        with open(csv_path, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.writer(f)
            writer.writerow([
                '索引', '留言內容', '人工標籤', 'Gemini預測標籤', '預測情緒',
                '判斷理由', '是否正確', '處理狀態', '錯誤信息', '原始Gemini回復'
            ])

            for result in results:
                is_correct = result['predicted_label'] == result['true_label'] if result['predicted_label'] else False
                status = '成功' if result['predicted_label'] else '失敗'

                writer.writerow([
                    result['index'],
                    result['content'],  # 不截斷，保留完整內容
                    result['true_label'],
                    result['predicted_label'] or '',
                    result['predicted_emotion'] or '',
                    result['reasoning'] or '',
                    '正確' if is_correct else '錯誤',
                    status,
                    result['error'] or '',
                    result.get('raw_response', '') or ''  # 保存原始 Gemini 回復
                ])

        logger.info(f"✅ 測試結果已儲存到: {output_dir}")
        logger.info(f"📊 正確率報告: {report_path}")
        logger.info(f"📋 預測結果CSV: {csv_path}")

        return report_path, csv_path

    def run_accuracy_test(self, csv_path: str, max_samples: int = None, output_dir: str = None):
        """執行準確率測試"""
        logger.info("開始 Gemini 準確率測試")

        # 載入訓練資料
        training_data = self.load_training_data(csv_path)
        if max_samples:
            training_data = training_data[:max_samples]
            logger.info(f"限制測試樣本數為: {max_samples}")

        # 分批處理
        all_results = []
        batches = [training_data[i:i + self.batch_size]
                  for i in range(0, len(training_data), self.batch_size)]

        logger.info(f"總共 {len(batches)} 個批次，每批 {self.batch_size} 條資料")

        start_time = time.time()

        for batch_idx, batch in enumerate(batches, 1):
            logger.info(f"處理批次 {batch_idx}/{len(batches)} ({len(batch)} 條資料)")

            # 使用線程池處理批次
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                future_to_data = {executor.submit(self.analyze_batch, [data]): data for data in batch}
                for future in as_completed(future_to_data):
                    batch_results = future.result()
                    all_results.extend(batch_results)

            # 每批次後的進度報告
            elapsed = time.time() - start_time
            progress = len(all_results) / len(training_data)
            eta = elapsed / progress * (1 - progress) if progress > 0 else 0

            logger.info(".1f"
                       ".1f")

            # 避免 API 限制，每批次間稍作休息
            if batch_idx < len(batches):
                time.sleep(1)

        # 計算最終指標
        metrics = self.calculate_metrics(all_results)

        # 儲存結果
        report_path, csv_path = self.save_results(all_results, metrics, output_dir)

        # 輸出最終報告
        logger.info("=" * 80)
        logger.info("測試完成！最終結果：")
        logger.info(".1f")
        logger.info(f"POSITIVE - Precision: {metrics['POSITIVE']['precision']:.3f}, "
                   f"Recall: {metrics['POSITIVE']['recall']:.3f}, "
                   f"F1: {metrics['POSITIVE']['f1_score']:.3f} "
                   f"(樣本數: {metrics['POSITIVE']['樣本數']})")
        logger.info(f"NEGATIVE - Precision: {metrics['NEGATIVE']['precision']:.3f}, "
                   f"Recall: {metrics['NEGATIVE']['recall']:.3f}, "
                   f"F1: {metrics['NEGATIVE']['f1_score']:.3f} "
                   f"(樣本數: {metrics['NEGATIVE']['樣本數']})")
        logger.info(".3f")
        logger.info(f"處理錯誤: {metrics['錯誤數']} 條")
        logger.info(".2f")
        logger.info("=" * 80)

        return metrics


def main():
    """主函數"""
    import argparse

    parser = argparse.ArgumentParser(description="Gemini 情感分析準確率測試")
    parser.add_argument(
        "--csv-path",
        default=str(PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data" / "sentiment_rerun_test_20260101_142056.csv"),
        help="訓練資料 CSV 檔案路徑"
    )
    parser.add_argument(
        "--max-samples",
        type=int,
        help="最大測試樣本數（用於快速測試）"
    )
    parser.add_argument(
        "--output-dir",
        default=str(PROJECT_ROOT / "backend" / "analytics" / "outputs" / "gemini_accuracy_test"),
        help="輸出目錄"
    )

    args = parser.parse_args()

    try:
        tester = GeminiAccuracyTester()
        metrics = tester.run_accuracy_test(args.csv_path, args.max_samples, args.output_dir)

        # 輸出最終摘要
        print("\n" + "="*80)
        print("🎯 Gemini 情感分析準確率測試完成")
        print(".1f")
        print(f"📊 POSITIVE F1: {metrics['POSITIVE']['f1_score']:.3f}")
        print(f"📊 NEGATIVE F1: {metrics['NEGATIVE']['f1_score']:.3f}")
        print(".3f")
        print("="*80)

    except Exception as e:
        logger.error(f"測試失敗: {e}")
        raise


if __name__ == "__main__":
    main()
