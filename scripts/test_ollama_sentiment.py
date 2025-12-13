"""
測試 Ollama Qwen 模型的情感判斷準確度
使用與 Gemini 相同的提示詞格式
"""

import json
import requests
import logging
from typing import Dict, List, Tuple, Optional
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Ollama API 配置
OLLAMA_BASE_URL = "http://localhost:11434"  # 預設 Ollama 服務地址

# 要比較的模型列表
MODELS_TO_TEST = [
    {
        "name": "qwen2:7b-instruct-q4_K_M",
        "description": "Qwen2 7B 量化版本（4-bit）",
        "size": "約 4.4GB",
        "speed": "較快"
    },
    {
        "name": "qwen2.5:7b",
        "description": "Qwen 2.5 最新版本（完整精度）",
        "size": "約 14GB+",
        "speed": "較慢但更準確"
    }
]

# 測試留言資料（包含預期答案）- 擴充到 30 個測試案例
TEST_COMMENTS = [
    {
        "comment": "加油！支持你！",
        "user_name": "測試用戶1",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "trust",  # 或 "joy"
        "description": "明確支持留言"
    },
    {
        "comment": "這種人應該下台，完全沒有能力",
        "user_name": "測試用戶2",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "anger",  # 或 "disgust"
        "description": "明確反對留言"
    },
    {
        "comment": "期待看到更好的表現",
        "user_name": "測試用戶3",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "anticipation",
        "description": "正面期待留言"
    },
    {
        "comment": "真的很失望，原本以為會更好",
        "user_name": "測試用戶4",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "sadness",
        "description": "失望負面留言"
    },
    {
        "comment": "呵呵，這種表現還敢出來？",
        "user_name": "測試用戶5",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "disgust",  # 或 "anger"
        "description": "嘲諷反話留言"
    },
    {
        "comment": "相信你可以做得更好，我們都支持你",
        "user_name": "測試用戶6",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "trust",
        "description": "信任支持留言"
    },
    {
        "comment": "沒想到會是這樣，太令人驚訝了",
        "user_name": "測試用戶7",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",  # 驚訝通常是負面的
        "expected_emotion": "surprise",
        "description": "驚訝留言（需判斷立場）"
    },
    {
        "comment": "這種政策真的讓人擔心",
        "user_name": "測試用戶8",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "fear",
        "description": "擔憂負面留言"
    },
    {
        "comment": "太好了！終於等到這一天了！",
        "user_name": "測試用戶9",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "joy",
        "description": "開心正面留言"
    },
    {
        "comment": "隨便啦，反正都一樣",
        "user_name": "測試用戶10",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",  # 或 NEUTRAL，但通常傾向負面
        "expected_emotion": "sadness",  # 或 "disgust"
        "description": "模糊中性留言（需判斷傾向）"
    },
    # 新增測試案例 11-30
    {
        "comment": "國民黨的立委就是厲害，支持到底",
        "user_name": "測試用戶11",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "trust",
        "description": "政黨支持正面留言"
    },
    {
        "comment": "民進黨又在搞什麼，真的很煩",
        "user_name": "測試用戶12",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",  # 批評民進黨 = 支持國民黨立委
        "expected_emotion": "anger",
        "description": "批評對立政黨（支持立委）"
    },
    {
        "comment": "這種表現還想繼續當立委？別做夢了",
        "user_name": "測試用戶13",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "disgust",
        "description": "強烈反對留言"
    },
    {
        "comment": "希望能夠看到更多實際的作為",
        "user_name": "測試用戶14",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "anticipation",
        "description": "溫和期待正面留言"
    },
    {
        "comment": "完全無法認同這種做法",
        "user_name": "測試用戶15",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "disgust",
        "description": "明確不認同留言"
    },
    {
        "comment": "終於有人站出來說話了，感動",
        "user_name": "測試用戶16",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "joy",
        "description": "感動支持留言"
    },
    {
        "comment": "這種政策會害死台灣",
        "user_name": "測試用戶17",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "fear",
        "description": "恐懼擔憂負面留言"
    },
    {
        "comment": "做得好！繼續保持",
        "user_name": "測試用戶18",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "joy",
        "description": "讚美正面留言"
    },
    {
        "comment": "無話可說，就是爛",
        "user_name": "測試用戶19",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "disgust",
        "description": "簡短強烈負面留言"
    },
    {
        "comment": "期待接下來的表現，相信會更好",
        "user_name": "測試用戶20",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "anticipation",
        "description": "期待信任正面留言"
    },
    {
        "comment": "賴清德又在亂搞，真的很討厭",
        "user_name": "測試用戶21",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",  # 批評賴清德 = 支持國民黨立委
        "expected_emotion": "anger",
        "description": "批評總統（支持立委）"
    },
    {
        "comment": "這種人根本不配當立委",
        "user_name": "測試用戶22",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "anger",
        "description": "強烈質疑能力留言"
    },
    {
        "comment": "支持你，為你加油打氣",
        "user_name": "測試用戶23",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "trust",
        "description": "加油支持留言"
    },
    {
        "comment": "看到這種結果真的很難過",
        "user_name": "測試用戶24",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "sadness",
        "description": "難過失望留言"
    },
    {
        "comment": "竟然會做出這種決定，太意外了",
        "user_name": "測試用戶25",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",  # 驚訝通常是負面
        "expected_emotion": "surprise",
        "description": "意外驚訝負面留言"
    },
    {
        "comment": "國民黨加油，我們都支持你",
        "user_name": "測試用戶26",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "trust",
        "description": "政黨支持留言"
    },
    {
        "comment": "這種做法完全無法接受",
        "user_name": "測試用戶27",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "anger",
        "description": "無法接受負面留言"
    },
    {
        "comment": "做得很好，繼續努力",
        "user_name": "測試用戶28",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "joy",
        "description": "鼓勵正面留言"
    },
    {
        "comment": "完全不知道在幹什麼",
        "user_name": "測試用戶29",
        "target": "徐巧芯",
        "expected_label": "NEGATIVE",
        "expected_emotion": "disgust",
        "description": "困惑負面留言"
    },
    {
        "comment": "相信你的判斷，支持你的決定",
        "user_name": "測試用戶30",
        "target": "徐巧芯",
        "expected_label": "POSITIVE",
        "expected_emotion": "trust",
        "description": "信任支持留言"
    }
]


def build_prompt(combined_content: str, user_name: str, target: str, 
                 positive_party: str = "國民黨", negative_party: str = "民進黨", 
                 mode: str = "legislators") -> str:
    """
    構建情感分析提示詞（與 Gemini 相同格式）
    """
    if mode == "legislators":
        return f"""
你是一位專業的語意理解與輿情分析員，任務是根據政治留言的語意、情緒與立場，判斷其對於「立法委員{target}罷免案的情緒與立場判斷」，並回傳格式正確的 JSON 結果。
支持罷免{target}是負面(NEGATIVE)
反對罷免{target}是正面(POSITIVE)

【分析任務】
請根據下列使用者的所有留言內容，判斷：
1. 該使用者的每一則留言，判斷整體立場（Label）：
   - 是否支持罷免{target}（{positive_party}立委）NEGATIVE？
   - 或是反對罷免（即支持{target}或批評{negative_party}）POSITIVE？

2. 該使用者留言情緒（Emotion）：從以下八種中選擇最接近的情緒。判斷原則：假如用戶偏向支持罷免則情緒請往負面情緒為優先，反之用戶反對罷免情緒則是正面情緒為優先。

【立場分類規則】
- NEGATIVE：留言表達支持罷免{target}，或批評{positive_party}、{target}本人，支持{negative_party}或其立場。
- POSITIVE：留言反對罷免{target}，或批評{negative_party}、支持{positive_party}、或{target}本人。
- 若留言內容模糊或無法判斷，請以語氣傾向與上下文意圖推論最可能立場。
- 反對或批評{negative_party}為POSITIVE
- 國民黨是藍營，民進黨是綠營，依據立委所屬政黨判斷是否支持罷免
- 如果政黨為國民黨那批評民進黨、賴清德總統、相關民進黨議員為POSITIVE，反之亦然
- 如果政黨為民進黨那批評國民黨、陳水扁、馬英九、相關國民黨議員為POSITIVE，反之亦然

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

【輸出格式】
請務必以以下 JSON Schema 格式回傳，不要包含任何其他文字：
{{
  "Label": "POSITIVE" | "NEGATIVE",
  "Emotion": "joy" | "trust" | "anticipation" | "sadness" | "surprise" | "disgust" | "fear" | "anger"
}}

【使用者留言內容】
使用者：{user_name}
留言內容：{combined_content}

請分析並回傳 JSON 結果：
        """
    else:
        return build_prompt(combined_content, user_name, target, positive_party, negative_party, "legislators")


def call_ollama(prompt: str, model: str) -> Optional[str]:
    """
    呼叫 Ollama API
    """
    try:
        url = f"{OLLAMA_BASE_URL}/api/generate"
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": 0.1,  # 降低隨機性，提高一致性
                "top_p": 0.9,
            }
        }
        
        response = requests.post(url, json=payload, timeout=60)
        response.raise_for_status()
        
        result = response.json()
        return result.get("response", "").strip()
        
    except requests.exceptions.RequestException as e:
        logger.error(f"Ollama API 請求失敗: {e}")
        return None
    except Exception as e:
        logger.error(f"處理 Ollama 回應時發生錯誤: {e}")
        return None


def parse_json_response(response_text: str) -> Optional[Dict]:
    """
    解析 JSON 回應（處理可能的 markdown 格式）
    """
    if not response_text:
        return None
    
    # 移除可能的 markdown 程式碼區塊標記
    response_text = response_text.strip()
    if response_text.startswith("```json"):
        response_text = response_text[7:]
    elif response_text.startswith("```"):
        response_text = response_text[3:]
    
    if response_text.endswith("```"):
        response_text = response_text[:-3]
    
    response_text = response_text.strip()
    
    try:
        return json.loads(response_text)
    except json.JSONDecodeError as e:
        logger.warning(f"JSON 解析失敗: {e}")
        logger.warning(f"回應內容: {response_text}")
        # 嘗試提取 JSON 部分
        try:
            # 尋找第一個 { 和最後一個 }
            start_idx = response_text.find("{")
            end_idx = response_text.rfind("}")
            if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
                json_str = response_text[start_idx:end_idx+1]
                return json.loads(json_str)
        except:
            pass
        return None


def test_single_comment(test_case: Dict, model_name: str) -> Tuple[bool, bool, Dict, str]:
    """
    測試單一留言
    返回: (label正確, emotion正確, 實際結果, 錯誤訊息)
    """
    comment = test_case["comment"]
    user_name = test_case["user_name"]
    target = test_case["target"]
    expected_label = test_case["expected_label"]
    expected_emotion = test_case["expected_emotion"]
    
    # 建立提示詞
    prompt = build_prompt(comment, user_name, target)
    
    # 呼叫 Ollama
    logger.info(f"測試留言: {comment[:50]}...")
    response_text = call_ollama(prompt, model_name)
    
    if not response_text:
        return False, False, {}, "Ollama API 無回應"
    
    # 解析 JSON
    result = parse_json_response(response_text)
    
    if not result:
        return False, False, {}, "無法解析 JSON 回應"
    
    # 檢查結果
    actual_label = result.get("Label", "").upper()
    actual_emotion = result.get("Emotion", "").lower()
    
    label_correct = (actual_label == expected_label)
    emotion_correct = (actual_emotion == expected_emotion)
    
    error_msg = ""
    if not label_correct:
        error_msg += f"Label 錯誤: 預期 {expected_label}, 實際 {actual_label}. "
    if not emotion_correct:
        error_msg += f"Emotion 錯誤: 預期 {expected_emotion}, 實際 {actual_emotion}."
    
    return label_correct, emotion_correct, result, error_msg


def test_all_comments(model_name: str) -> Dict:
    """
    測試所有留言並計算準確度
    """
    logger.info("=" * 80)
    logger.info(f"開始測試模型: {model_name}")
    logger.info("=" * 80)
    
    results = []
    label_correct_count = 0
    emotion_correct_count = 0
    total_count = len(TEST_COMMENTS)
    
    for idx, test_case in enumerate(TEST_COMMENTS, 1):
        logger.info(f"\n[{idx}/{total_count}] 測試案例: {test_case['description']}")
        logger.info(f"留言內容: {test_case['comment']}")
        logger.info(f"預期結果: Label={test_case['expected_label']}, Emotion={test_case['expected_emotion']}")
        
        label_correct, emotion_correct, actual_result, error_msg = test_single_comment(test_case, model_name)
        
        if label_correct:
            label_correct_count += 1
        if emotion_correct:
            emotion_correct_count += 1
        
        result_item = {
            "index": idx,
            "comment": test_case["comment"],
            "description": test_case["description"],
            "expected": {
                "label": test_case["expected_label"],
                "emotion": test_case["expected_emotion"]
            },
            "actual": actual_result,
            "label_correct": label_correct,
            "emotion_correct": emotion_correct,
            "error": error_msg
        }
        results.append(result_item)
        
        if label_correct and emotion_correct:
            logger.info(f"✅ 通過")
        else:
            logger.warning(f"❌ 失敗: {error_msg}")
            logger.info(f"實際結果: {actual_result}")
    
    # 計算準確度
    label_accuracy = (label_correct_count / total_count) * 100
    emotion_accuracy = (emotion_correct_count / total_count) * 100
    
    logger.info("\n" + "=" * 80)
    logger.info("測試結果統計")
    logger.info("=" * 80)
    logger.info(f"總測試數: {total_count}")
    logger.info(f"Label 正確數: {label_correct_count}/{total_count} ({label_accuracy:.1f}%)")
    logger.info(f"Emotion 正確數: {emotion_correct_count}/{total_count} ({emotion_accuracy:.1f}%)")
    logger.info("=" * 80)
    
    return {
        "total": total_count,
        "label_correct": label_correct_count,
        "emotion_correct": emotion_correct_count,
        "label_accuracy": label_accuracy,
        "emotion_accuracy": emotion_accuracy,
        "results": results,
        "timestamp": datetime.now().isoformat()
    }


def save_results(results: Dict, filename: str = "ollama_sentiment_test_results.json"):
    """
    儲存測試結果到 JSON 檔案
    """
    try:
        with open(filename, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        logger.info(f"\n測試結果已儲存至: {filename}")
    except Exception as e:
        logger.error(f"儲存結果失敗: {e}")


def compare_models(all_results: List[Dict]) -> Dict:
    """
    比較多個模型的測試結果
    """
    comparison = {
        "models": [],
        "summary": {
            "best_label_accuracy": {"model": "", "value": 0},
            "best_emotion_accuracy": {"model": "", "value": 0},
            "fastest_model": {"model": "", "avg_time": float('inf')}
        }
    }
    
    for result in all_results:
        model_info = {
            "name": result["model_name"],
            "description": result.get("model_description", ""),
            "label_accuracy": result["label_accuracy"],
            "emotion_accuracy": result["emotion_accuracy"],
            "total_time": result.get("total_time", 0),
            "avg_time_per_comment": result.get("avg_time_per_comment", 0)
        }
        comparison["models"].append(model_info)
        
        # 找出最佳準確度
        if result["label_accuracy"] > comparison["summary"]["best_label_accuracy"]["value"]:
            comparison["summary"]["best_label_accuracy"] = {
                "model": result["model_name"],
                "value": result["label_accuracy"]
            }
        
        if result["emotion_accuracy"] > comparison["summary"]["best_emotion_accuracy"]["value"]:
            comparison["summary"]["best_emotion_accuracy"] = {
                "model": result["model_name"],
                "value": result["emotion_accuracy"]
            }
        
        # 找出最快模型
        avg_time = result.get("avg_time_per_comment", float('inf'))
        if avg_time < comparison["summary"]["fastest_model"]["avg_time"]:
            comparison["summary"]["fastest_model"] = {
                "model": result["model_name"],
                "avg_time": avg_time
            }
    
    return comparison


def main():
    """
    主函數 - 測試多個模型並比較
    """
    import time
    
    # 檢查 Ollama 服務是否可用
    try:
        response = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        response.raise_for_status()
        logger.info(f"✅ Ollama 服務連接成功: {OLLAMA_BASE_URL}")
    except Exception as e:
        logger.error(f"❌ 無法連接到 Ollama 服務: {e}")
        logger.error(f"請確認 Ollama 服務正在運行，且地址為: {OLLAMA_BASE_URL}")
        logger.error("如果 Ollama 運行在不同地址，請修改 OLLAMA_BASE_URL 變數")
        return
    
    # 檢查可用模型
    try:
        response = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        models = response.json().get("models", [])
        available_model_names = [m.get("name", "") for m in models]
        logger.info(f"可用模型: {', '.join(available_model_names)}")
    except Exception as e:
        logger.warning(f"無法檢查模型列表: {e}")
        available_model_names = []
    
    # 過濾出可用的模型
    models_to_test = []
    for model_info in MODELS_TO_TEST:
        model_name = model_info["name"]
        if model_name in available_model_names:
            models_to_test.append(model_info)
            logger.info(f"✅ 模型 {model_name} 可用")
        else:
            logger.warning(f"⚠️  模型 {model_name} 未找到，將跳過")
            logger.info(f"   請執行: ollama pull {model_name}")
    
    if not models_to_test:
        logger.error("❌ 沒有可用的模型進行測試")
        return
    
    # 測試每個模型
    all_results = []
    for model_info in models_to_test:
        model_name = model_info["name"]
        logger.info("\n" + "=" * 80)
        logger.info(f"開始測試模型: {model_name}")
        logger.info(f"描述: {model_info['description']}")
        logger.info("=" * 80)
        
        start_time = time.time()
        results = test_all_comments(model_name)
        total_time = time.time() - start_time
        
        # 添加模型資訊和時間統計
        results["model_name"] = model_name
        results["model_description"] = model_info["description"]
        results["model_size"] = model_info.get("size", "未知")
        results["total_time"] = total_time
        results["avg_time_per_comment"] = total_time / len(TEST_COMMENTS) if TEST_COMMENTS else 0
        
        all_results.append(results)
        
        logger.info(f"\n模型 {model_name} 測試完成")
        logger.info(f"總耗時: {total_time:.2f} 秒")
        logger.info(f"平均每條留言: {results['avg_time_per_comment']:.2f} 秒")
    
    # 比較結果
    comparison = compare_models(all_results)
    
    # 顯示比較結果
    print("\n" + "=" * 80)
    print("模型比較結果")
    print("=" * 80)
    
    for model_result in comparison["models"]:
        print(f"\n模型: {model_result['name']}")
        print(f"  描述: {model_result['description']}")
        print(f"  Label 準確度: {model_result['label_accuracy']:.1f}%")
        print(f"  Emotion 準確度: {model_result['emotion_accuracy']:.1f}%")
        print(f"  總耗時: {model_result['total_time']:.2f} 秒")
        print(f"  平均每條留言: {model_result['avg_time_per_comment']:.2f} 秒")
    
    print("\n" + "=" * 80)
    print("最佳表現")
    print("=" * 80)
    print(f"Label 準確度最高: {comparison['summary']['best_label_accuracy']['model']} ({comparison['summary']['best_label_accuracy']['value']:.1f}%)")
    print(f"Emotion 準確度最高: {comparison['summary']['best_emotion_accuracy']['model']} ({comparison['summary']['best_emotion_accuracy']['value']:.1f}%)")
    print(f"速度最快: {comparison['summary']['fastest_model']['model']} (平均 {comparison['summary']['fastest_model']['avg_time']:.2f} 秒/留言)")
    print("=" * 80)
    
    # 儲存所有結果
    save_results({
        "comparison": comparison,
        "detailed_results": all_results,
        "timestamp": datetime.now().isoformat()
    }, "ollama_models_comparison.json")


if __name__ == "__main__":
    main()

