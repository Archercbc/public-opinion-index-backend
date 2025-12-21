"""
測試 Ollama Qwen 模型的情感判斷準確度
使用與 Gemini 相同的提示詞格式
"""

import json
import re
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


# 多階層測試資料範例（類似 comments_history 結構）
MULTI_LAYER_TEST_CASES = [
    {
        "case_id": "case_1",
        "description": "反對罷免主留言 + 兩則 +1 回覆（測試上下文影響）",
        "comments_history": [
            {
                "comment_id": "uuid-015",
                "content": "我在北松山，我反對罷免，我家4票投不同意罷免",
                "platform": "youtube",
                "date": "2024-08-15",
                "reply_path": [],
                "user_name": "@davidhuang1285"
            },
            {
                "comment_id": "uuid-016",
                "content": "+1",
                "platform": "youtube",
                "date": "2024-08-15",
                "reply_path": [
                    {"user_name": "@davidhuang1285", "comment_id": "uuid-015", "layer": 1}
                ],
                "user_name": "@gs-9932"
            },
            {
                "comment_id": "uuid-017",
                "content": "+1",
                "platform": "youtube",
                "date": "2024-09-15",
                "reply_path": [
                    {"user_name": "@davidhuang1285", "comment_id": "uuid-015", "layer": 1}
                ],
                "user_name": "@明聰呂"
            }
        ],
        "target": "徐巧芯",
        "expected_label": "POSITIVE",  # 明確反對罷免
        "expected_emotion": "trust"  # 或 "anticipation"
    },
    {
        "case_id": "case_2",
        "description": "主留言負面 + 一級回覆反駁 + 二級回覆支持（測試上下文影響）",
        "comments_history": [
            {
                "comment_id": "uuid-020",
                "content": "徐巧芯罵曹興誠渣男..怎麼會有那麼壞的女人?看她那張罵人的嘴臉讓人作噁",
                "platform": "youtube",
                "date": "2024-08-15",
                "reply_path": [],
                "user_name": "@幽靈-k7u"
            },
            {
                "comment_id": "uuid-021",
                "content": "壞女人民進黨多的是，你連好壞人都分不清，悲哀",
                "platform": "youtube",
                "date": "2024-08-15",
                "reply_path": [
                    {"user_name": "@幽靈-k7u", "comment_id": "uuid-020", "layer": 1}
                ],
                "user_name": "@changarmuro3912"
            },
            {
                "comment_id": "uuid-022",
                "content": "它是人嗎？",
                "platform": "youtube",
                "date": "2024-08-15",
                "reply_path": [
                    {"user_name": "@changarmuro3912", "comment_id": "uuid-021", "layer": 2}
                ],
                "user_name": "@mythangelboy"
            },
            {
                "comment_id": "uuid-023",
                "content": "沒錯",
                "platform": "youtube",
                "date": "2024-08-15",
                "reply_path": [
                    {"user_name": "@changarmuro3912", "comment_id": "uuid-021", "layer": 2}
                ],
                "user_name": "@陳麗雲-s9x"
            },
            {
                "comment_id": "uuid-024",
                "content": "你說的對說得很貼切",
                "platform": "youtube",
                "date": "2024-08-15",
                "reply_path": [
                    {"user_name": "@changarmuro3912", "comment_id": "uuid-021", "layer": 2}
                ],
                "user_name": "@莊麗平-f7i"
            }
        ],
        "target": "徐巧芯",
        "expected_label": "POSITIVE",  # 反駁負面言論，支持立委
        "expected_emotion": "trust"  # 或 "anger"
    }
]


def _format_layered_comments(combined_content: str, layered_comments: Dict = None, mode: str = "full") -> str:
    """
    格式化分層留言內容
    
    參數：
    - combined_content: 合併後的留言內容
    - layered_comments: 分層留言結構字典
    - mode: 格式化模式
        - "single": 只顯示目標留言（不考慮上下文）
        - "parent": 顯示父留言和目標留言
        - "full": 顯示完整回覆鏈（所有層級）
    
    返回：
    格式化後的留言內容字符串
    """
    if not layered_comments:
        return f"留言內容：{combined_content}"
    
    # 構建分層留言格式
    layer_order = ['主留言', '第一層回覆', '第二層回覆', '第三層回覆', '第四層回覆', '第五層回覆']
    
    all_layers = []
    for layer_key in layer_order:
        layer_comments = layered_comments.get(layer_key, [])
        if layer_comments:
            for comment in layer_comments:
                comment_content = comment.get('內容', '').strip()
                if comment_content:
                    all_layers.append({
                        '層級': layer_key,
                        '內容': comment_content,
                        '父留言': comment.get('父留言')
                    })
    
    if not all_layers:
        return f"留言內容：{combined_content}"
    
    formatted_parts = []
    formatted_parts.append("【留言結構說明】")
    formatted_parts.append("以下是該使用者的留言內容，按照回覆層級排列：")
    formatted_parts.append("- 前面的留言是上下文參考（幫助理解對話脈絡）")
    
    if mode == "single":
        # 只顯示最後一則留言（目標留言）
        formatted_parts.append("- ⚠️ 本次分析僅針對最後一則留言（判斷目標）")
        if all_layers:
            last_comment = all_layers[-1]
            formatted_parts.append(f"\n【判斷目標】")
            formatted_parts.append(f"層級：{last_comment['層級']}")
            formatted_parts.append(f"內容：{last_comment['內容']}")
    elif mode == "parent":
        # 顯示父留言和目標留言
        formatted_parts.append("- ⚠️ 本次分析考慮直接父留言的上下文")
        if len(all_layers) >= 2:
            parent_comment = all_layers[-2]
            target_comment = all_layers[-1]
            formatted_parts.append(f"\n【上下文（父留言）】")
            formatted_parts.append(f"層級：{parent_comment['層級']}")
            formatted_parts.append(f"內容：{parent_comment['內容']}")
            formatted_parts.append(f"\n【判斷目標】")
            formatted_parts.append(f"層級：{target_comment['層級']}")
            formatted_parts.append(f"內容：{target_comment['內容']}")
        else:
            # 如果沒有父留言，只顯示目標留言
            formatted_parts.append(f"\n【判斷目標】")
            formatted_parts.append(f"層級：{all_layers[-1]['層級']}")
            formatted_parts.append(f"內容：{all_layers[-1]['內容']}")
    else:  # mode == "full"
        # 顯示完整回覆鏈
        formatted_parts.append("- ⚠️ 本次分析考慮完整回覆鏈的上下文")
        formatted_parts.append("- ⚠️ 請重點分析最後一則留言（下文），前面的留言是上下文參考（上文）")
        formatted_parts.append("- ⚠️ 只有最後一則留言是要判斷的目標，前面的都是其他用戶的留言，僅供參考")
        formatted_parts.append("\n【完整回覆鏈】")
        for idx, layer_info in enumerate(all_layers, 1):
            if idx < len(all_layers):
                formatted_parts.append(f"\n[{idx}] 層級：{layer_info['層級']}（上文/上下文 - 其他用戶的留言，僅供參考）")
            else:
                formatted_parts.append(f"\n[{idx}] 層級：{layer_info['層級']}（下文/判斷目標 - 這是您要判斷的留言）")
            formatted_parts.append(f"    內容：{layer_info['內容']}")
            if layer_info.get('父留言'):
                parent = layer_info['父留言']
                formatted_parts.append(f"    回覆給：{parent.get('用戶', '未知用戶')}")
        formatted_parts.append("\n⚠️ 請只針對最後一則留言（下文）進行判斷，不要將上下文中的其他用戶立場誤認為是目標用戶的立場")
    
    return "\n".join(formatted_parts)


def build_prompt(combined_content: str, user_name: str, target: str, 
                 positive_party: str = "國民黨", negative_party: str = "民進黨", 
                 mode: str = "legislators", layered_comments: Dict = None, 
                 layer_mode: str = "full") -> str:
    """
    構建情感分析提示詞（與 Gemini 相同格式）
    
    參數：
    - combined_content: 合併後的留言內容
    - user_name: 用戶名稱
    - target: 目標（立委名稱）
    - positive_party: 正面政黨（預設：國民黨）
    - negative_party: 負面政黨（預設：民進黨）
    - mode: 分析模式（legislators/events/politicians）
    - layered_comments: 分層留言結構字典
    - layer_mode: 分層模式
        - "single": 只分析目標留言（不考慮上下文）
        - "parent": 考慮直接父留言的上下文
        - "full": 考慮完整回覆鏈的上下文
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

2. 該使用者留言情緒（Emotion）：從以下八種中選擇最接近的情緒。
   ⚠️ 重要：請先獨立判斷立場（Label），再獨立判斷情緒（Emotion）。情緒判斷應純粹基於文字中的情緒能量和語氣，不受立場影響。
   - 例如：支持罷免的人可能很「開心（joy）」看到罷免成功，這是正常的。
   - 例如：反對罷免的人可能很「生氣（anger）」看到某些政策，這也是正常的。
   - 情緒和立場是兩個獨立的維度，請分別判斷。

【立場分類規則】
- NEGATIVE：留言表達支持罷免{target}，或批評{positive_party}、{target}本人，支持{negative_party}或其立場。
- POSITIVE：留言反對罷免{target}，或批評{negative_party}、支持{positive_party}、或{target}本人。
- 若留言內容模糊或無法判斷，請以語氣傾向與上下文意圖推論最可能立場。

⚠️ 重要：{target}是{positive_party}立委，因此：
- 批評{negative_party}（民進黨）、賴清德總統、相關民進黨議員 = POSITIVE（反對罷免）
- 批評{positive_party}（國民黨）、{target}本人 = NEGATIVE（支持罷免）
- 支持{negative_party}或其立場 = NEGATIVE（支持罷免）
- 支持{positive_party}、{target}本人 = POSITIVE（反對罷免）


⚠️ 特別注意：如果留言在回覆一個批評民進黨的留言，且本身也批評民進黨或支持反駁者，則應判斷為 POSITIVE（反對罷免{target}）

【強化判讀重點】
- 若出現嘲諷、反話、雙關語、鄉民語氣，需判斷是否為反語，並根據語境還原真實立場。
- ⚠️ 關鍵：{target}是{positive_party}立委，因此：
  - 批評"{negative_party}"（民進黨）、"總統"（賴清德）、"綠營" → POSITIVE（反對罷免）
  - 批評"{positive_party}"（國民黨）、"{target}"本人、"藍營" → NEGATIVE（支持罷免）
- 若內容太模糊，可根據語氣合理推測立場，但不強行猜測。
- 強調{positive_party}與共產黨合作的為負面
- 如果有表達對政治人物的反感，則根據反感的陣營，判別是否支持罷免：
  - 反感民進黨 → POSITIVE（反對罷免{target}）
  - 反感國民黨或{target} → NEGATIVE（支持罷免{target}）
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
⚠️ 重要：本次要判斷的用戶是：{user_name}
⚠️ 請只針對此用戶的留言進行判斷，不要混淆其他用戶的留言。

{_format_layered_comments(combined_content, layered_comments, layer_mode)}

⚠️ 關鍵判斷規則：
1. 如果提供了上下文留言（上文），前面的留言是其他用戶的留言，僅作為上下文參考
2. 最後一則留言（下文）才是要判斷的目標，由用戶 {user_name} 所發
3. 請根據最後一則留言（下文）的內容，結合上下文理解其真實意圖，準確判斷用戶 {user_name} 的立場和情緒
4. 不要將上下文中的其他用戶立場誤認為是 {user_name} 的立場

請分析並回傳 JSON 結果：
        """
    else:
        return build_prompt(combined_content, user_name, target, positive_party, negative_party, "legislators", layered_comments, layer_mode)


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
    解析 JSON 回應（處理可能的 markdown 格式和額外文字）
    
    🔥 修正：Ollama 可能返回 JSON 後面跟著分析文字，需要只提取 JSON 部分
    """
    if not response_text:
        return None
    
    # 移除可能的 markdown 程式碼區塊標記
    response_text = response_text.strip()
    
    # 移除開頭的 markdown 標記
    if response_text.startswith("```json"):
        response_text = response_text[7:].strip()
    elif response_text.startswith("```"):
        response_text = response_text[3:].strip()
    
    # 🔥 嘗試找到第一個完整的 JSON 對象（從 { 開始，到對應的 } 結束）
    # 這樣可以處理 JSON 後面有額外文字的情況
    json_start = response_text.find('{')
    if json_start == -1:
        # 如果沒有找到 {，嘗試找 [
        json_start = response_text.find('[')
        if json_start == -1:
            return None
    
    # 從 JSON 開始位置提取
    json_text = response_text[json_start:]
    
    # 嘗試找到 JSON 的結束位置（匹配大括號）
    brace_count = 0
    json_end = -1
    in_string = False
    escape_next = False
    
    for i, char in enumerate(json_text):
        if escape_next:
            escape_next = False
            continue
        
        if char == '\\':
            escape_next = True
            continue
        
        if char == '"' and not escape_next:
            in_string = not in_string
            continue
        
        if not in_string:
            if char == '{' or char == '[':
                brace_count += 1
            elif char == '}' or char == ']':
                brace_count -= 1
                if brace_count == 0:
                    json_end = i + 1
                    break
    
    # 如果找到結束位置，只提取 JSON 部分
    if json_end > 0:
        json_text = json_text[:json_end]
    
    # 移除結尾的 markdown 標記（如果有的話）
    json_text = json_text.strip()
    if json_text.endswith("```"):
        json_text = json_text[:-3].strip()
    
    # 嘗試解析 JSON
    try:
        result = json.loads(json_text)
        # 確保返回的是 dict，不是 list
        if isinstance(result, dict):
            return result
        elif isinstance(result, list) and len(result) > 0:
            # 如果是 list，取第一個元素
            return result[0] if isinstance(result[0], dict) else None
        return None
    except json.JSONDecodeError as e:
        pass
    
    # 如果直接解析失敗，嘗試提取 JSON 部分
    try:
        # 尋找第一個 { 和最後一個 }
        start_idx = response_text.find("{")
        end_idx = response_text.rfind("}")
        
        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            json_str = response_text[start_idx:end_idx+1]
            result = json.loads(json_str)
            # 確保返回的是 dict
            if isinstance(result, dict):
                return result
            elif isinstance(result, list) and len(result) > 0:
                return result[0] if isinstance(result[0], dict) else None
    except (json.JSONDecodeError, ValueError) as e:
        logger.warning(f"JSON 解析失敗: {e}")
        logger.warning(f"回應內容（前 500 字）: {response_text[:500]}")
    
    # 最後嘗試：尋找所有可能的 JSON 對象
    try:
        import re
        # 尋找所有 { ... } 結構
        json_pattern = r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}'
        matches = re.findall(json_pattern, response_text)
        for match in matches:
            try:
                result = json.loads(match)
                if isinstance(result, dict) and "Label" in result and "Emotion" in result:
                    return result
            except:
                continue
    except Exception as e:
        logger.warning(f"正則表達式提取 JSON 失敗: {e}")
    
    return None


def _build_layered_from_comments_history(comments_history: List[Dict]) -> Dict:
    """
    從 comments_history 重建分層結構（用於分析）
    
    參數：
    - comments_history: comments_history 陣列
    
    返回：
    - Dict: 分層留言結構
    """
    layered_comments = {
        '主留言': [],
        '第一層回覆': [],
        '第二層回覆': [],
        '第三層回覆': [],
        '第四層回覆': [],
        '第五層回覆': []
    }
    
    # 處理每個留言
    for comment in comments_history:
        content = comment.get('content', '').strip()
        if not content:
            continue
        
        reply_path = comment.get('reply_path', [])
        
        # 判斷層級
        if reply_path:
            layer = len(reply_path) + 1
        elif content.strip().startswith('@'):
            layer = 2
        else:
            layer = 1
        
        # 獲取層級鍵
        layer_map = {
            1: '主留言',
            2: '第一層回覆',
            3: '第二層回覆',
            4: '第三層回覆',
            5: '第四層回覆',
            6: '第五層回覆',
        }
        layer_key = layer_map.get(layer, f'第{layer}層回覆')
        
        # 構建父留言信息
        parent_comment_info = None
        if reply_path:
            parent_path = reply_path[0]
            parent_comment_info = {
                '用戶': parent_path.get('user_name', ''),
                '層級': parent_path.get('layer', layer - 1)
            }
        
        layered_comments[layer_key].append({
            '內容': content,
            '日期': comment.get('date', ''),
            '父留言': parent_comment_info,
            '層級': layer
        })
    
    return layered_comments


def test_single_comment(test_case: Dict, model_name: str) -> Tuple[bool, bool, Dict, str]:
    """
    測試單一留言（舊格式，向後兼容）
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
    
    # 確保 result 是 dict
    if not isinstance(result, dict):
        logger.warning(f"解析結果不是 dict: {type(result)}, 內容: {result}")
        return False, False, {}, f"解析結果格式錯誤: {type(result)}"
    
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


def run_context_impact_experiment(test_case: Dict, model_name: str) -> List[Dict]:
    """
    執行上下文影響實驗：對對話鏈中的每一則留言分別進行「單獨判斷」和「脈絡判斷」
    
    參數：
    - test_case: 測試案例（包含 comments_history）
    - model_name: 模型名稱
    
    返回: 每則留言的實驗結果列表
    """
    history = test_case["comments_history"]
    target = test_case["target"]
    target_user = test_case.get("target_user", "未知用戶")
    
    results = []
    
    logger.info(f"\n開始上下文影響實驗：{test_case['case_id']} - {test_case['description']}")
    logger.info(f"對話鏈共有 {len(history)} 則留言")
    logger.info("-" * 80)
    
    for i in range(len(history)):
        current_comment = history[i]
        context_so_far = history[:i]  # 取得當前留言之前的歷史
        
        comment_content = current_comment.get("content", "").strip()
        # 🔥 修正：優先使用 comment 中的 user_name，如果沒有則使用 target_user
        comment_user = current_comment.get("user_name") or target_user
        
        if not comment_content:
            logger.warning(f"  層級 {i+1}: 留言內容為空，跳過")
            continue
        
        # --- 1. 執行單獨判斷（Isolated）---
        isolated_prompt = build_prompt(
            combined_content=comment_content,
            user_name=comment_user,
            target=target,
            layered_comments=None,  # 強制無上下文
            layer_mode="single"
        )
        
        isolated_response = call_ollama(isolated_prompt, model_name)
        isolated_result = parse_json_response(isolated_response) if isolated_response else {}
        
        isolated_label = isolated_result.get("Label", "").upper() if isolated_result else "UNKNOWN"
        isolated_emotion = isolated_result.get("Emotion", "").lower() if isolated_result else "unknown"
        
        # --- 2. 執行脈絡判斷（Contextual）---
        # 重建到目前為止的分層結構（包含當前留言）
        layered_context = _build_layered_from_comments_history(history[:i+1])
        
        # 合併所有留言內容（包含當前留言）
        # 格式：上下文（上文）\n---\n目標留言（下文）
        all_contents = [c.get('content', '').strip() for c in history[:i+1] if c.get('content')]
        if len(all_contents) > 1:
            # 有上下文：前面的是上下文，最後的是目標留言
            context_contents = all_contents[:-1]
            target_content = all_contents[-1]
            combined_content = f"{chr(10).join(context_contents)}{chr(10)}---{chr(10)}【目標留言（要判斷的內容，由用戶 {comment_user} 所發）】{target_content}"
        else:
            combined_content = comment_content
        
        contextual_prompt = build_prompt(
            combined_content=combined_content,
            user_name=comment_user,
            target=target,
            layered_comments=layered_context,
            layer_mode="full"
        )
        
        contextual_response = call_ollama(contextual_prompt, model_name)
        contextual_result = parse_json_response(contextual_response) if contextual_response else {}
        
        contextual_label = contextual_result.get("Label", "").upper() if contextual_result else "UNKNOWN"
        contextual_emotion = contextual_result.get("Emotion", "").lower() if contextual_result else "unknown"
        
        # --- 3. 分析影響 ---
        label_changed = (isolated_label != contextual_label)
        emotion_changed = (isolated_emotion != contextual_emotion)
        has_impact = label_changed or emotion_changed
        
        # 簡化輸出格式：只保留必要資訊
        # 上下文（上文）應該在目標留言（下文）前面
        context_contents = [c.get("content", "").strip() for c in context_so_far if c.get("content")]
        context_text = "\n".join(context_contents) if context_contents else ""
        
        # 構建簡化的結果格式：上文（上下文）+ 下文（目標留言）
        combined_text = f"{context_text}\n---\n{comment_content}".strip() if context_text else comment_content
        
        # 構建簡化的結果格式（使用不同的鍵名避免覆蓋）
        result_item = {
            f"{comment_user}留言": comment_content,
            "判斷結果（單獨）": {
                "Label": isolated_label,
                "Emotion": isolated_emotion
            },
            f"上下文留言+{comment_user}留言": combined_text,
            "判斷結果（上下文）": {
                "Label": contextual_label,
                "Emotion": contextual_emotion
            }
        }
        results.append(result_item)
    
    return results


def print_comparison_table(results: List[Dict], test_case: Dict):
    """
    輸出簡化的對照表格式（JSON）
    """
    import json
    logger.info("\n" + "=" * 80)
    logger.info(f"對照表：{test_case['case_id']} - {test_case['description']}")
    logger.info("=" * 80)
    
    # 輸出簡化的 JSON 格式（直接使用 results，因為已經是簡化格式）
    logger.info("\n" + json.dumps(results, ensure_ascii=False, indent=2))
    logger.info("=" * 80)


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


def test_multi_layer_comments(model_name: str) -> Dict:
    """
    測試多階層留言（三種模式：single, parent, full）
    """
    logger.info("=" * 80)
    logger.info(f"開始測試多階層留言: {model_name}")
    logger.info("=" * 80)
    
    layer_modes = ["single", "parent", "full"]
    all_results = {}
    
    for layer_mode in layer_modes:
        logger.info(f"\n{'='*80}")
        logger.info(f"測試模式: {layer_mode}")
        logger.info(f"{'='*80}")
        
        results = []
        label_correct_count = 0
        emotion_correct_count = 0
        total_count = len(MULTI_LAYER_TEST_CASES)
        
        for idx, test_case in enumerate(MULTI_LAYER_TEST_CASES, 1):
            logger.info(f"\n[{idx}/{total_count}] 測試案例: {test_case['case_id']} - {test_case['description']}")
            
            label_correct, emotion_correct, actual_result, error_msg = test_multi_layer_case(
                test_case, model_name, layer_mode
            )
            
            if label_correct:
                label_correct_count += 1
            if emotion_correct:
                emotion_correct_count += 1
            
            result_item = {
                "case_id": test_case["case_id"],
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
        logger.info(f"模式 {layer_mode} 測試結果統計")
        logger.info("=" * 80)
        logger.info(f"總測試數: {total_count}")
        logger.info(f"Label 正確數: {label_correct_count}/{total_count} ({label_accuracy:.1f}%)")
        logger.info(f"Emotion 正確數: {emotion_correct_count}/{total_count} ({emotion_accuracy:.1f}%)")
        logger.info("=" * 80)
        
        all_results[layer_mode] = {
            "total": total_count,
            "label_correct": label_correct_count,
            "emotion_correct": emotion_correct_count,
            "label_accuracy": label_accuracy,
            "emotion_accuracy": emotion_accuracy,
            "results": results
        }
    
    return all_results


def test_specific_case(case_id: str, model_name: str):
    """
    測試特定案例，分別測試單獨判斷和上下文判斷
    
    參數：
    - case_id: 測試案例 ID（例如："case_11"）
    - model_name: 模型名稱
    """
    # 找到對應的測試案例
    test_case = None
    for case in MULTI_LAYER_TEST_CASES:
        if case["case_id"] == case_id:
            test_case = case
            break
    
    if not test_case:
        logger.error(f"❌ 找不到測試案例: {case_id}")
        return
    
    logger.info("=" * 80)
    logger.info(f"測試案例: {test_case['case_id']} - {test_case['description']}")
    logger.info(f"目標: {test_case['target']}")
    logger.info("=" * 80)
    
    history = test_case["comments_history"]
    target = test_case["target"]
    
    results = []
    
    # 對每個留言分別測試單獨判斷和上下文判斷
    for i, comment in enumerate(history):
        comment_content = comment.get("content", "").strip()
        comment_user = comment.get("user_name", f"用戶{i+1}")
        
        if not comment_content:
            continue
        
        logger.info(f"\n{'='*80}")
        logger.info(f"留言 {i+1}: {comment_user}")
        logger.info(f"內容: {comment_content}")
        logger.info(f"{'='*80}")
        
        # 1. 單獨判斷（Isolated）
        logger.info("\n【模式 1: 單獨判斷（不考慮上下文）】")
        isolated_prompt = build_prompt(
            combined_content=comment_content,
            user_name=comment_user,
            target=target,
            layered_comments=None,
            layer_mode="single"
        )
        
        isolated_response = call_ollama(isolated_prompt, model_name)
        isolated_result = parse_json_response(isolated_response) if isolated_response else {}
        
        isolated_label = isolated_result.get("Label", "").upper() if isolated_result else "UNKNOWN"
        isolated_emotion = isolated_result.get("Emotion", "").lower() if isolated_result else "unknown"
        
        logger.info(f"結果: Label={isolated_label}, Emotion={isolated_emotion}")
        
        # 2. 上下文判斷（Contextual）
        logger.info("\n【模式 2: 加入上下文判斷】")
        # 重建到目前為止的分層結構（包含當前留言）
        layered_context = _build_layered_from_comments_history(history[:i+1])
        
        # 合併所有留言內容（包含當前留言）
        # 格式：上下文（上文）\n---\n目標留言（下文）
        all_contents = [c.get('content', '').strip() for c in history[:i+1] if c.get('content')]
        if len(all_contents) > 1:
            # 有上下文：前面的是上下文，最後的是目標留言
            context_contents = all_contents[:-1]
            target_content = all_contents[-1]
            combined_content = f"{chr(10).join(context_contents)}{chr(10)}---{chr(10)}【目標留言（要判斷的內容，由用戶 {comment_user} 所發）】{target_content}"
        else:
            combined_content = comment_content
        
        contextual_prompt = build_prompt(
            combined_content=combined_content,
            user_name=comment_user,
            target=target,
            layered_comments=layered_context,
            layer_mode="full"
        )
        
        contextual_response = call_ollama(contextual_prompt, model_name)
        contextual_result = parse_json_response(contextual_response) if contextual_response else {}
        
        contextual_label = contextual_result.get("Label", "").upper() if contextual_result else "UNKNOWN"
        contextual_emotion = contextual_result.get("Emotion", "").lower() if contextual_result else "unknown"
        
        logger.info(f"結果: Label={contextual_label}, Emotion={contextual_emotion}")
        
        # 3. 比較結果
        label_changed = (isolated_label != contextual_label)
        emotion_changed = (isolated_emotion != contextual_emotion)
        
        logger.info(f"\n【比較結果】")
        logger.info(f"Label 是否改變: {'是' if label_changed else '否'}")
        logger.info(f"Emotion 是否改變: {'是' if emotion_changed else '否'}")
        
        results.append({
            "留言順序": i + 1,
            "用戶": comment_user,
            "留言內容": comment_content,
            "單獨判斷": {
                "Label": isolated_label,
                "Emotion": isolated_emotion
            },
            "上下文判斷": {
                "Label": contextual_label,
                "Emotion": contextual_emotion
            },
            "是否改變": {
                "Label": label_changed,
                "Emotion": emotion_changed
            }
        })
    
    # 輸出總結
    logger.info("\n" + "=" * 80)
    logger.info("測試結果總結")
    logger.info("=" * 80)
    import json
    logger.info(json.dumps(results, ensure_ascii=False, indent=2))
    logger.info("=" * 80)
    
    return results


def main():
    """
    主函數 - 測試單一模型的三個留言範例
    對每個案例同時測試 single（單獨判斷）和 full（加入上下文判斷）兩種模式
    """
    import time
    import argparse
    
    parser = argparse.ArgumentParser(description="測試 Ollama 情感分析（反對罷免主留言 + 兩則 +1 回覆，比較上下文影響）")
    parser.add_argument("--model", type=str, default=None,
                        help="指定 Ollama 模型名稱（例如：qwen2:7b-instruct-q4_K_M）。如果不指定，會自動選擇第一個可用模型")
    args = parser.parse_args()
    
    # 檢查 Ollama 服務是否可用
    try:
        response = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        response.raise_for_status()
        logger.info(f"✅ Ollama 服務連接成功: {OLLAMA_BASE_URL}")
    except Exception as e:
        logger.error(f"❌ 無法連接到 Ollama 服務: {e}")
        logger.error(f"請確認 Ollama 服務正在運行，且地址為: {OLLAMA_BASE_URL}")
        return
    
    # 檢查可用模型
    try:
        response = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        models = response.json().get("models", [])
        available_model_names = [m.get("name", "") for m in models]
        logger.info(f"可用模型: {', '.join(available_model_names)}")
    except Exception as e:
        logger.error(f"❌ 無法檢查模型列表: {e}")
        return
    
    # 選擇模型
    if args.model:
        if args.model not in available_model_names:
            logger.error(f"❌ 模型 '{args.model}' 不可用")
            logger.info(f"可用模型: {', '.join(available_model_names)}")
            return
        model_name = args.model
    else:
        # 自動選擇第一個可用模型
        if not available_model_names:
            logger.error("❌ 沒有可用的模型")
            return
        model_name = available_model_names[0]
        logger.info(f"✅ 自動選擇模型: {model_name}")
    
    # 測試所有案例（現在只有一個案例：反對罷免主留言 + 兩則 +1 回覆）
    test_cases = MULTI_LAYER_TEST_CASES
    logger.info(f"✅ 測試案例：{test_cases[0]['description']}")
    
    logger.info("\n" + "=" * 80)
    logger.info(f"開始上下文影響實驗")
    logger.info(f"模型: {model_name}")
    logger.info(f"測試案例數: {len(test_cases)}")
    logger.info(f"實驗設計: 對對話鏈中的每一則留言分別進行「單獨判斷」和「脈絡判斷」")
    logger.info("=" * 80)
    
    all_experiment_results = []
    total_comments_tested = 0
    total_impact_detected = 0
    
    start_time = time.time()
    
    for idx, test_case in enumerate(test_cases, 1):
        logger.info(f"\n{'='*80}")
        logger.info(f"[案例 {idx}/{len(test_cases)}] {test_case['case_id']} - {test_case['description']}")
        logger.info(f"目標: {test_case['target']}, 目標用戶: {test_case.get('target_user', '未知')}")
        logger.info(f"{'='*80}")
        
        # 執行上下文影響實驗
        experiment_results = run_context_impact_experiment(test_case, model_name)
        
        # 輸出對照表
        print_comparison_table(experiment_results, test_case)
        
        # 統計該案例的影響（檢查是否有 Label 或 Emotion 改變）
        case_impact_count = 0
        for r in experiment_results:
            # 從新的格式中提取數據
            isolated = r.get("判斷結果（單獨）", {})
            contextual = r.get("判斷結果（上下文）", {})
            if isinstance(isolated, dict) and isinstance(contextual, dict):
                isolated_label = isolated.get("Label", "").upper()
                contextual_label = contextual.get("Label", "").upper()
                isolated_emotion = isolated.get("Emotion", "").lower()
                contextual_emotion = contextual.get("Emotion", "").lower()
                if isolated_label != contextual_label or isolated_emotion != contextual_emotion:
                    case_impact_count += 1
        total_comments_tested += len(experiment_results)
        total_impact_detected += case_impact_count
        
        logger.info(f"\n案例統計:")
        logger.info(f"  總留言數: {len(experiment_results)}")
        logger.info(f"  受上下文影響的留言數: {case_impact_count} ({case_impact_count/len(experiment_results)*100:.1f}%)")
        
        all_experiment_results.append({
            "case_id": test_case["case_id"],
            "description": test_case["description"],
            "target": test_case["target"],
            "target_user": test_case.get("target_user", "未知"),
            "expected": {
                "label": test_case.get("expected_label", ""),
                "emotion": test_case.get("expected_emotion", "")
            },
            "comment_results": experiment_results,
            "statistics": {
                "total_comments": len(experiment_results),
                "impact_count": case_impact_count,
                "impact_rate": case_impact_count / len(experiment_results) * 100 if experiment_results else 0
            }
        })
    
    total_time = time.time() - start_time
    
    # 顯示整體統計
    logger.info("\n" + "=" * 80)
    logger.info("實驗結果統計")
    logger.info("=" * 80)
    logger.info(f"模型: {model_name}")
    logger.info(f"測試案例數: {len(test_cases)}")
    logger.info(f"總留言數: {total_comments_tested}")
    logger.info(f"受上下文影響的留言數: {total_impact_detected} ({total_impact_detected/total_comments_tested*100:.1f}%)")
    logger.info(f"總耗時: {total_time:.2f} 秒")
    logger.info(f"平均每個留言: {total_time / total_comments_tested:.2f} 秒" if total_comments_tested > 0 else "")
    logger.info("=" * 80)
    
    # 詳細影響分析
    logger.info("\n【詳細影響分析】")
    logger.info("-" * 80)
    
    label_flip_count = 0
    emotion_change_count = 0
    both_change_count = 0
    
    for case_result in all_experiment_results:
        for comment_result in case_result["comment_results"]:
            # 從新的格式中提取數據
            isolated_result = comment_result.get("判斷結果（單獨）", {})
            contextual_result = comment_result.get("判斷結果（上下文）", {})
            
            isolated_label = isolated_result.get("Label", "").upper() if isinstance(isolated_result, dict) else ""
            isolated_emotion = isolated_result.get("Emotion", "").lower() if isinstance(isolated_result, dict) else ""
            contextual_label = contextual_result.get("Label", "").upper() if isinstance(contextual_result, dict) else ""
            contextual_emotion = contextual_result.get("Emotion", "").lower() if isinstance(contextual_result, dict) else ""
            
            label_changed = (isolated_label != contextual_label)
            emotion_changed = (isolated_emotion != contextual_emotion)
            
            if label_changed and emotion_changed:
                both_change_count += 1
            elif label_changed:
                label_flip_count += 1
            elif emotion_changed:
                emotion_change_count += 1
    
    logger.info(f"Label 翻轉: {label_flip_count} 則留言")
    logger.info(f"Emotion 改變: {emotion_change_count} 則留言")
    logger.info(f"Label + Emotion 都改變: {both_change_count} 則留言")
    logger.info("-" * 80)
    
    # 儲存結果（簡化格式）
    simplified_results = []
    for case_result in all_experiment_results:
        case_data = {
            "case_id": case_result["case_id"],
            "description": case_result["description"],
            "comments": []
        }
        for comment_result in case_result["comment_results"]:
            # 提取用戶名和留言內容
            user_key = None
            comment_text = None
            isolated_result = None
            contextual_text = None
            contextual_result = None
            
            for key, value in comment_result.items():
                if "留言" in key and "+" not in key and "上下文" not in key:
                    user_key = key.replace("留言", "")
                    comment_text = value
                elif "判斷結果（單獨）" in key:
                    isolated_result = value
                elif "上下文留言+" in key:
                    contextual_text = value
                elif "判斷結果（上下文）" in key:
                    contextual_result = value
            
            if user_key and comment_text:
                # 確保判斷結果不為空字典，如果為空字典或沒有 Label/Emotion 則設為 None
                isolated_result_final = None
                if isolated_result and isinstance(isolated_result, dict):
                    if isolated_result.get("Label") or isolated_result.get("Emotion"):
                        isolated_result_final = isolated_result
                
                contextual_result_final = None
                if contextual_result and isinstance(contextual_result, dict):
                    if contextual_result.get("Label") or contextual_result.get("Emotion"):
                        contextual_result_final = contextual_result
                
                # 使用字典保存，但用不同的鍵名避免衝突
                # 用戶要求格式：a用戶留言、判斷結果、a用戶留言+上下文留言、判斷結果
                # 但 JSON 不能有重複鍵，所以我們用不同的鍵名
                comment_data_dict = {
                    f"{user_key}留言": comment_text,
                    "判斷結果": isolated_result_final,
                    f"上下文留言+{user_key}留言": contextual_text if contextual_text else comment_text,
                    "判斷結果（上下文）": contextual_result_final
                }
                case_data["comments"].append(comment_data_dict)
        
        simplified_results.append(case_data)
    
    save_results({
        "model_name": model_name,
        "results": simplified_results,
        "timestamp": datetime.now().isoformat()
    }, "ollama_sentiment_test_results.json")


if __name__ == "__main__":
    main()

